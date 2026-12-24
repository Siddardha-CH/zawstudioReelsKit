import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.delivery.profiles import PLATFORMS
from reelskit.project.assets import AssetRecord, save_manifest
from reelskit.project.config import check_project, default_config, validate_config, warnings
from reelskit.project.margins import Element, covered, violations
from reelskit.project.scaffold import FOLDERS, scaffold
from reelskit.standards import MAX_DURATION_S, MIN_DURATION_S
from support import scene, touch


class ScaffoldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_expected_layout_is_created(self) -> None:
        target = scaffold(self.root, "summer-in-gdansk")
        for folder in FOLDERS:
            self.assertTrue((target / folder).is_dir(), folder)
        self.assertIn("# Brief: summer-in-gdansk", (target / "brief.md").read_text(encoding="utf-8"))

    def test_bad_slug_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            scaffold(self.root, "Bad Name")

    def test_existing_project_is_not_overwritten(self) -> None:
        scaffold(self.root, "reel")
        with self.assertRaises(FileExistsError):
            scaffold(self.root, "reel")


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = scaffold(Path(self.enterContext(tempfile.TemporaryDirectory())), "reel")

    def configure(self, **changes: Any) -> None:
        path = self.project / "data" / "reel.json"
        path.write_text(json.dumps(default_config("reel") | changes), encoding="utf-8")

    def test_fresh_project_passes(self) -> None:
        self.assertEqual(check_project(self.project), [])

    def test_settings_written_by_older_versions_still_pass(self) -> None:
        self.configure(resolution=[1080, 1920], fps=60)
        self.assertEqual(check_project(self.project), [])

    def test_unknown_delivery_choices_are_reported(self) -> None:
        self.configure(resolution=[1920, 1080], content="opera", platform="radio", quality="best")
        self.assertEqual(len(check_project(self.project)), 4)

    def test_unknown_field_is_reported_with_the_closest_name(self) -> None:
        self.configure(platfrom="tiktok", colour="red")
        self.assertEqual(
            check_project(self.project),
            ["unknown field: colour", "unknown field: platfrom, did you mean platform?"],
        )

    def test_wrong_types_are_refused(self) -> None:
        self.configure(loudness_lufs="loud", lines=5, slug=7, duration_s=True)
        self.assertEqual(
            check_project(self.project),
            [
                "slug must be a text",
                f"duration_s must be a number from {MIN_DURATION_S} to {MAX_DURATION_S}",
                "loudness_lufs must be a number, such as -14",
                "lines must be a list of texts",
            ],
        )
        self.configure(lines=["first", 2])
        self.assertEqual(check_project(self.project), ["lines must be a list of texts"])

    def test_loudness_target_is_optional(self) -> None:
        config = default_config("reel")
        del config["loudness_lufs"]
        (self.project / "data" / "reel.json").write_text(json.dumps(config), encoding="utf-8")
        self.assertEqual(check_project(self.project), [])

    def test_margin_violation_is_reported(self) -> None:
        self.configure(elements=[{"name": "card", "x": 10, "width": 300}])
        self.assertEqual(check_project(self.project), ["card: left edge at 10 px, minimum is 130 px"])

    def test_covered_element_is_reported_for_the_chosen_platform(self) -> None:
        title = {"name": "title", "x": 130, "width": 820, "y": 250, "height": 200}
        self.configure(elements=[title])
        self.assertEqual(
            check_project(self.project), ["title: top edge at 250 px, the apps cover everything above 288 px"]
        )
        self.configure(elements=[title], platform="tiktok")
        self.assertEqual(check_project(self.project), [])

    def test_invalid_element_is_reported(self) -> None:
        card = {"name": "card", "x": 130, "width": 300}
        for element in ({"name": "card"}, card | {"y": 300}, card | {"height": 300}, card | {"y": 300, "height": "x"}):
            with self.subTest(element=element):
                self.configure(elements=[element])
                self.assertIn("invalid element", check_project(self.project)[0])

    def test_broken_json_is_reported(self) -> None:
        (self.project / "data" / "reel.json").write_text("{", encoding="utf-8")
        self.assertIn("invalid JSON", check_project(self.project)[0])

    def film_problems(self, content: object) -> list[str]:
        text = content if isinstance(content, str) else json.dumps(content)
        (self.project / "data" / "film.json").write_text(text, encoding="utf-8")
        return check_project(self.project)

    def test_broken_film_file_is_reported(self) -> None:
        self.assertIn("film.json: invalid JSON", self.film_problems("{")[0])
        self.assertEqual(
            self.film_problems({"fps": 999}),
            ["film.json: missing fields: background, duration_s, font, scenes, size"],
        )

    def test_wrong_values_and_missing_files_in_a_film_are_reported(self) -> None:
        film = {"duration_s": 15, "fps": 999, "size": [1080, 1920], "background": "#000000", "font": "none.ttf"}
        problems = self.film_problems(film | {"scenes": [scene(end=20)], "provider": "radio"})
        self.assertEqual(len(problems), 4)
        for part in ("fps must be one of", "missing font file", "ends after the film", "unknown provider 'radio'"):
            self.assertTrue(any(problem.startswith("film.json: ") and part in problem for problem in problems), part)
        self.assertEqual(
            self.film_problems(film | {"scenes": [scene(start="0")]}),
            ["film.json: scenes item 1: start must be a number"],
        )

    def test_valid_film_passes(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        touch(self.project / "Main.ttf")
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.assertEqual(self.film_problems(film | {"scenes": [scene()]}), [])

    def test_audio_without_a_license_gives_a_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        track, assets = touch(Path("work/assets/music/song.mp3")), Path("work/assets")
        self.assertEqual(self.film_problems(film | {"scenes": [scene()]})[1:], [])
        self.assertEqual(warnings(self.project), [])
        self.film_problems(film | {"scenes": [scene()], "audio": {"file": track.as_posix()}})
        for license_name, expected in ((None, 1), ("", 1), ("CC0", 0)):
            if license_name is not None:
                save_manifest(assets, [AssetRecord("song", "music", "music/song.mp3", "", license_name)])
            with self.subTest(license=license_name):
                notes = warnings(self.project)
                self.assertEqual(len(notes), expected)
                self.assertTrue(all("song.mp3 has no license" in note for note in notes))

    def test_wrong_fps_and_format_are_reported(self) -> None:
        errors = validate_config(default_config("reel") | {"fps": 29, "format": "16:9"})
        self.assertEqual(errors, ["format must be 9:16", "fps must be one of: auto, 24, 25, 30, 50, 60"])


class MarginTests(unittest.TestCase):
    def test_element_inside_the_safe_area_passes(self) -> None:
        self.assertEqual(violations([Element("title", x=130, width=820)]), [])

    def test_each_crossed_edge_is_reported(self) -> None:
        self.assertEqual(violations([Element("label", 20, 137)]), ["label: left edge at 20 px, minimum is 130 px"])
        self.assertEqual(violations([Element("text", 900, 200)]), ["text: right edge at 1100 px, maximum is 950 px"])

    def test_negative_size_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Element("bad", x=0, width=-1)
        with self.assertRaises(ValueError):
            Element("bad", x=0, width=1, y=0, height=-1)

    def test_covered_edges_are_inclusive_and_named(self) -> None:
        for name, (top, bottom) in {"instagram": (269, 1248), "tiktok": (240, 1260), "youtube": (288, 1248)}.items():
            with self.subTest(platform=name):
                platform = PLATFORMS[name]
                self.assertEqual(covered([Element("text", 130, 820, top, bottom - top)], platform), [])
                self.assertEqual(
                    covered([Element("text", 130, 820, top - 1, bottom - top + 2)], platform),
                    [
                        f"text: top edge at {top - 1} px, {name} covers everything above {top} px",
                        f"text: bottom edge at {bottom + 1} px, {name} covers everything below {bottom} px",
                    ],
                )

    def test_shared_profile_is_as_strict_as_every_platform(self) -> None:
        shared = PLATFORMS["all"].zones
        for platform in PLATFORMS.values():
            self.assertGreaterEqual(shared.top, platform.zones.top)
            self.assertGreaterEqual(shared.bottom, platform.zones.bottom)

    def test_elements_without_a_height_are_not_checked_vertically(self) -> None:
        self.assertEqual(covered([Element("title", 130, 820)], PLATFORMS["all"]), [])


if __name__ == "__main__":
    unittest.main()
