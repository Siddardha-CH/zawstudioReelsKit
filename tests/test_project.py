import contextlib
import json
import tempfile
import tomllib
import unittest
from codecs import BOM_UTF8
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.profiles import AUTO, CONTENT, PLATFORMS
from reelskit.project import captions
from reelskit.project import scaffold as scaffolding
from reelskit.project.assets import AssetRecord, load_manifest, save_manifest
from reelskit.project.config import check_project, default_config, length_notes, validate_config, warnings
from reelskit.project.margins import Element, covered, violations
from reelskit.project.params import Entry
from reelskit.project.scaffold import CLONED_SAMPLE, FOLDERS, PACKED_SAMPLE, run_folder, sample_folder, scaffold
from support import ROOT, scene, tiny_font, touch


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

    def test_existing_files_stay_as_they_are(self) -> None:
        files = [touch(self.root / "reel" / name, b"mine") for name in ("brief.md", "film/film.js", "data/motion.json")]
        with self.assertRaises(FileExistsError):
            scaffold(self.root, "reel")
        self.assertCountEqual([path for path in self.root.rglob("*") if path.is_file()], files)
        self.assertEqual({file.read_bytes() for file in files}, {b"mine"})

    def test_sample_film_is_ready_to_render(self) -> None:
        self.enterContext(contextlib.chdir(self.root))
        for projects in ("work/projects", "my films", "."):
            with self.subTest(projects=projects):
                target = scaffold(Path(projects), "reel")
                film = json.loads((target / "data" / "motion.json").read_text(encoding="utf-8"))
                self.assertEqual(film["page"], (target / "film" / "index.html").as_posix())
                self.assertEqual((check_project(target), warnings(target)), ([], []))
                for file in (ROOT / CLONED_SAMPLE / "film").iterdir():
                    self.assertEqual((target / "film" / file.name).read_bytes(), file.read_bytes())

    def test_project_outside_the_current_folder_runs_from_its_parent(self) -> None:
        (self.root / "here").mkdir()
        self.enterContext(contextlib.chdir(self.root / "here"))
        target = scaffold(Path("../there"), "reel")
        folder = run_folder(target)
        self.assertTrue(folder.samefile(self.root / "there"))
        with contextlib.chdir(folder):
            self.assertEqual((check_project(Path("reel")), warnings(Path("reel"))), ([], []))

    def test_sample_film_has_one_length(self) -> None:
        target = scaffold(self.root, "reel")
        reel, film = (json.loads((target / "data" / name).read_text("utf-8")) for name in ("reel.json", "motion.json"))
        self.assertEqual(reel["duration_s"], film["duration"])
        self.assertIn(f"const DURATION = {film['duration']};", (target / "film" / "film.js").read_text("utf-8"))

    def test_sample_comes_from_the_package_or_the_clone(self) -> None:
        code = ROOT / "src" / "reelskit" / "project" / "scaffold.py"
        with mock.patch.object(scaffolding, "__file__", str(code)):
            self.assertEqual(sample_folder(), ROOT / CLONED_SAMPLE)
        packed = self.root / "reelskit" / PACKED_SAMPLE
        packed.mkdir(parents=True)
        with mock.patch.object(scaffolding, "__file__", str(self.root / "reelskit" / "project" / "scaffold.py")):
            self.assertTrue(sample_folder().samefile(packed))

    def test_build_packs_the_sample_where_the_code_looks_for_it(self) -> None:
        settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        wheel = settings["tool"]["hatch"]["build"]["targets"]["wheel"]
        self.assertIn(CLONED_SAMPLE.as_posix(), wheel["only-include"])
        self.assertEqual(wheel["sources"][CLONED_SAMPLE.as_posix()], ("reelskit" / PACKED_SAMPLE).as_posix())


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(root))
        self.project = scaffold(root, "reel")

    def configure(self, **changes: Any) -> None:
        path = self.project / "data" / "reel.json"
        path.write_text(json.dumps(default_config("reel") | changes), encoding="utf-8")

    def test_fresh_project_passes(self) -> None:
        self.assertEqual(check_project(self.project), [])

    def test_missing_and_unused_film_files_give_a_warning(self) -> None:
        text, animation = (self.project / "data" / name for name in ("film.json", "motion.json"))
        film = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        text.write_text(json.dumps(film | {"scenes": [scene()]}), encoding="utf-8")
        self.assertEqual(
            warnings(self.project),
            ["motion.json is rendered and film.json is not: delete data/motion.json to render film.json"],
        )
        animation.unlink()
        self.assertEqual(warnings(self.project), [])
        text.unlink()
        self.assertEqual(check_project(self.project), [])
        self.assertRegex(warnings(self.project)[0], r"^no film to render yet: .*motion\.json .*film\.json")

    def test_values_are_only_for_the_film_that_is_rendered(self) -> None:
        text, animation = (self.project / "data" / name for name in ("film.json", "motion.json"))
        film = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        touch(Path("Main.ttf"))
        text.write_text(json.dumps(film | {"scenes": [scene()]}), encoding="utf-8")
        params = {"price": {"type": "number", "default": 39}}
        animation.write_text(
            json.dumps(json.loads(animation.read_text(encoding="utf-8")) | {"params": params}), encoding="utf-8"
        )
        self.assertEqual(check_project(self.project, given={"price": Entry("--set price", 49)}), [])
        wrong = check_project(self.project, given={"price": Entry("--set price", "49")})
        self.assertEqual(wrong, ["--set price: must be a number such as 49 or 49.99, not '49'"])

    def test_settings_written_by_older_versions_still_pass(self) -> None:
        self.configure(resolution=[1080, 1920], fps=60, loudness_lufs=-14)
        self.assertEqual(check_project(self.project), [])

    def test_every_value_written_by_init_passes(self) -> None:
        for content in (AUTO, *CONTENT):
            for platform in PLATFORMS:
                with self.subTest(content=content, platform=platform):
                    self.assertEqual(validate_config(default_config("reel", content, platform)), [])

    def test_sample_project_passes(self) -> None:
        self.enterContext(contextlib.chdir(ROOT))
        self.assertEqual(check_project(Path("templates/project")), [])

    def test_new_projects_have_no_loudness_field(self) -> None:
        self.assertNotIn("loudness_lufs", default_config("reel"))

    def test_every_wrong_field_is_named_at_once(self) -> None:
        self.configure(platfrom="tiktok", mood="calm", loudness_lufs="loud", lines=5, slug=None, fps=29)
        self.assertEqual(
            check_project(self.project),
            [
                "reel.json: unknown field platfrom, did you mean platform?",
                "reel.json: unknown fields: mood",
                "reel.json: slug must be text",
                "reel.json: lines must be a list",
                "reel.json: loudness_lufs must be a number",
                "reel.json: fps must be one of: auto, 24, 25, 30, 50, 60",
            ],
        )

    def test_missing_fields_are_reported_once(self) -> None:
        self.assertEqual(
            validate_config({"quality": "best"}),
            [
                "reel.json: missing fields: duration_s, elements, format, fps, resolution, slug",
                "reel.json: unknown quality 'best'. Available: draft, standard, master",
            ],
        )

    def test_wrong_types_are_refused(self) -> None:
        length, nan = "duration_s must be a number from 3 to 180", float("nan")
        for name, value, problem in (
            ("duration_s", True, length),
            ("duration_s", nan, length),
            ("duration_s", "30", length),
            ("fps", True, "fps must be one of: auto, 24, 25, 30, 50, 60"),
            ("resolution", 1080, "unknown resolution '1080'. Available: auto, 720p, 1080p, 4k"),
            ("content", "opera", f"unknown content 'opera'. Available: auto, {', '.join(CONTENT)}"),
            ("platform", ["tiktok"], f"unknown platform '['tiktok']'. Available: {', '.join(PLATFORMS)}"),
            ("format", 9, "format must be one of: 9:16, 4:5, 1:1, 16:9"),
            ("elements", {}, "elements must be a list"),
            ("loop", "yes", "loop must be true or false"),
            ("loop", 1, "loop must be true or false"),
            ("lines", ["Hook", 5], "lines item 2 must be text"),
            ("allowed_parts", None, "allowed_parts must be a list"),
            ("allowed_parts", ["black"], "allowed_parts item 1 must be an object"),
            ("loudness_lufs", nan, "loudness_lufs must be a number"),
            ("loudness_lufs", None, "loudness_lufs must be a number"),
        ):
            with self.subTest(field=name, value=value):
                self.configure(**{name: value})
                self.assertEqual(check_project(self.project), [f"reel.json: {problem}"])

    def test_unknown_delivery_choices_are_reported(self) -> None:
        self.configure(resolution=[1920, 1080], content="opera", platform="radio", quality="best")
        self.assertEqual(len(check_project(self.project)), 4)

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
        problem = "title: top edge at 250 px, instagram covers everything above 269 px"
        self.assertEqual(check_project(self.project, platform="instagram"), [problem])

    def test_invalid_element_is_reported(self) -> None:
        card = {"name": "card", "x": 130, "width": 300}
        for element, problem in (
            ({"name": "card"}, "missing fields: width, x"),
            (card | {"y": 300}, "card: y and height must be set together"),
            (card | {"height": 300}, "card: y and height must be set together"),
            (card | {"y": 300, "height": "x"}, "height must be a number"),
            (card | {"x": "130"}, "x must be a number"),
            (card | {"heigth": 300}, "unknown field heigth, did you mean height?"),
        ):
            with self.subTest(element=element):
                self.configure(elements=[card, element])
                self.assertEqual(check_project(self.project), [f"reel.json: elements item 2: {problem}"])

    def test_wrong_allowed_part_is_reported(self) -> None:
        part = {"kind": "frozen", "start": 8, "end": 12.5}
        for changes, problem in (
            ({"kind": "still"}, "kind must be one of: black, frozen, silent"),
            ({"kind": 1}, "kind must be text"),
            ({"end": "12"}, "end must be a number"),
            ({"end": 8}, "start must be 0 or more and lower than end"),
            ({"star": 1}, "unknown field star, did you mean start?"),
        ):
            with self.subTest(changes=changes):
                self.configure(allowed_parts=[part, part | changes])
                self.assertEqual(check_project(self.project), [f"reel.json: allowed_parts item 2: {problem}"])
        self.configure(allowed_parts=[part])
        self.assertEqual(check_project(self.project), [])

    def test_broken_json_is_reported(self) -> None:
        (self.project / "data" / "reel.json").write_text("{", encoding="utf-8")
        self.assertIn("invalid JSON", check_project(self.project)[0])

    def test_project_files_work_with_and_without_a_bom(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        for name in ("film.html", "work/assets/music/song.mp3"):
            touch(Path(name))
        touch(Path("Main.ttf"), tiny_font("AHi"))
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        files = {
            "data/reel.json": default_config("reel") | {"duration_s": 15},
            "data/film.json": film | {"scenes": [scene()], "audio": {"file": "work/assets/music/song.mp3"}},
            "data/motion.json": {"page": "film.html", "duration": 15},
            "data/captions.json": {"captions": [{"start": 0, "end": 2, "text": "Hi"}]},
            "work/assets/manifest.json": {
                "assets": [asdict(AssetRecord("song", "music", "music/song.mp3", "", "CC0"))]
            },
        }
        for encoding in ("utf-8", "utf-8-sig"):
            with self.subTest(encoding=encoding):
                for name, content in files.items():
                    Path(name).write_text(json.dumps(content), encoding=encoding)
                self.assertEqual(check_project(self.project), [])
                self.assertEqual(
                    warnings(self.project),
                    ["motion.json is rendered and film.json is not: delete data/motion.json to render film.json"],
                )

    def test_files_saved_by_the_kit_have_no_bom(self) -> None:
        texts, manifest = self.project / "data" / "captions.json", self.project / "manifest.json"
        captions.save(texts, [captions.Caption(0, 2, "Hi")])
        save_manifest(self.project, [AssetRecord("song", "music", "music/song.mp3", "")])
        for path in (texts, manifest):
            path.write_bytes(BOM_UTF8 + path.read_bytes())
        captions.save(texts, captions.load(texts))
        save_manifest(self.project, load_manifest(self.project))
        saved = [path for path in self.project.rglob("*") if path.is_file()]
        self.assertEqual(len(saved), 9)
        self.assertEqual(
            [path.name for path in saved if path.read_bytes().startswith(BOM_UTF8)], ["captions.backup-1.json"]
        )

    def film_problems(self, content: object) -> list[str]:
        (self.project / "data" / "motion.json").unlink(missing_ok=True)
        text = content if isinstance(content, str) else json.dumps(content)
        (self.project / "data" / "film.json").write_text(text, encoding="utf-8")
        return check_project(self.project)

    def test_broken_film_file_is_reported(self) -> None:
        self.assertIn("film.json: invalid JSON", self.film_problems("{")[0])
        self.assertEqual(
            self.film_problems({"fps": 999}),
            ["film.json: missing fields: background, duration_s, font, scenes, size"],
        )

    def test_old_loudness_field_in_a_film_points_to_the_right_one(self) -> None:
        self.assertEqual(
            self.film_problems({"loudness_lufs": -16})[0],
            "film.json: unknown field loudness_lufs, did you mean audio_lufs?",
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

    def test_text_film_is_checked_for_the_chosen_platform(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        touch(self.project / "Main.ttf", tiny_font("A"))
        self.configure(platform="tiktok", duration_s=15)
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.assertEqual(self.film_problems(film | {"scenes": [scene(align="right")]}), [])
        problems = check_project(self.project, platform="snapchat")
        self.assertEqual(
            problems, ["film.json: scene 1: right edge at 950 px, snapchat covers everything right of 918 px"]
        )

    def test_valid_film_passes(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        touch(self.project / "Main.ttf")
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.assertEqual(self.film_problems(film | {"scenes": [scene()]}), [])

    def test_characters_missing_in_a_font_are_problems_and_an_unreadable_font_is_a_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        self.configure(duration_s=15)
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        touch(self.project / "Main.ttf", tiny_font("A"))
        problems = self.film_problems(film | {"scenes": [scene(), scene(text="Ą")]})
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("film.json: scene 2: characters missing in Main.ttf, "))
        touch(self.project / "Main.ttf", b"wOFF")
        self.assertEqual(self.film_problems(film | {"scenes": [scene(text="Ą")]}), [])
        self.assertEqual(
            warnings(self.project),
            ["film.json: Main.ttf is not a TrueType or OpenType font, so its characters were not checked"],
        )

    def test_different_film_lengths_give_one_warning_with_every_place(self) -> None:
        self.configure()
        (self.project / "data" / "motion.json").unlink()
        cases = (
            ("motion.json", "duration", {"duration": 1}),
            ("film.json", "duration_s", {"duration_s": 1}),
        )
        for name, field, content in cases:
            with self.subTest(name):
                path = touch(self.project / "data" / name, json.dumps(content).encode())
                self.assertEqual(
                    length_notes(self.project, 30),
                    [
                        f"different film lengths: 30 s in reel.json (duration_s), 1 s in {name} ({field}). "
                        f"The render uses {name}, set the same length everywhere"
                    ],
                )
                path.unlink()

    def test_length_of_the_page_is_named_when_a_render_knows_it(self) -> None:
        self.configure()
        touch(self.project / "data" / "motion.json", b'{"duration": 30}')
        for page in (None, 30):
            self.assertEqual(length_notes(self.project, 30, page), [])
        notes = length_notes(self.project, 30, 9)
        self.assertEqual(len(notes), 1)
        self.assertIn("30 s in motion.json (duration), 9 s in the film page (duration in createFilm).", notes[0])

    def test_only_a_difference_above_one_frame_is_reported(self) -> None:
        for engine_fps, project_fps, longest in (
            (None, "auto", 1 / 24),
            (None, 60, 1 / 60),
            (50, "auto", 1 / 50),
            (25, 60, 1 / 25),
        ):
            for difference, expected in ((longest, 0), (-longest, 0), (longest + 0.001, 1), (-longest - 0.001, 1)):
                with self.subTest(engine=engine_fps, project=project_fps, difference=difference):
                    self.configure(fps=project_fps, duration_s=4)
                    film = {"duration": 4 + difference} | ({"fps": engine_fps} if engine_fps else {})
                    touch(self.project / "data" / "motion.json", json.dumps(film).encode())
                    self.assertEqual(len(warnings(self.project)), expected)

    def test_lengths_are_not_compared_without_a_second_place(self) -> None:
        self.assertEqual(warnings(self.project), [])
        (self.project / "data" / "reel.json").unlink()
        touch(self.project / "data" / "motion.json", b'{"duration": 4}')
        self.assertEqual(length_notes(self.project, 30), [])

    def test_audio_without_a_license_gives_a_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        self.configure(duration_s=15)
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
        voice = touch(Path("work/assets/music/voice.wav"))
        sounds = {"voice": {"file": voice.as_posix()}, "music": {"file": track.as_posix()}}
        self.film_problems(film | {"scenes": [scene()]} | sounds)
        self.assertEqual([note.split()[1] for note in warnings(self.project)], [voice.as_posix()])
        save_manifest(assets, [])
        self.assertEqual([note.split()[1] for note in warnings(self.project)], [voice.as_posix(), track.as_posix()])

    def test_clip_without_a_license_gives_one_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        self.configure(duration_s=15)
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        assets = Path("work/assets")
        clips = [{"file": touch(assets / "video" / name).as_posix()} for name in ("a.mp4", "b.mp4", "a.mp4")]
        save_manifest(assets, [AssetRecord("b", "video", "video/b.mp4", "", "own work")])
        self.enterContext(mock.patch("shutil.which", return_value=None))
        self.film_problems(
            film | {"scenes": [scene(start=index, end=index + 1, clip=clip) for index, clip in enumerate(clips)]}
        )
        unchecked, *notes = warnings(self.project)
        self.assertIn("ffmpeg and ffprobe not found in PATH, so the length, sound and colors", unchecked)
        self.assertEqual(len(notes), 1)
        self.assertIn("film.json: work/assets/video/a.mp4 has no license in an asset manifest", notes[0])

    def test_deleted_recording_of_a_cut_clip_is_only_a_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        self.enterContext(mock.patch("shutil.which", return_value=None))
        self.configure(duration_s=15)
        assets, project = Path("work/assets"), Path()
        clip = touch(project / "video" / "cut-01.mp4").as_posix()
        names = [f"work/assets/video/{name}.mp4" for name in ("town", "oven")]
        cuts = [{"file": name, "from": 0, "to": 1} for name in names]
        assets.mkdir(parents=True)
        touch(Path("Main.ttf"), tiny_font("A"))
        touch(project / "data" / "cuts.json", json.dumps({"cuts": cuts}).encode())
        save_manifest(assets, [AssetRecord("town", "video", "video/town.mp4", "", "own work")])
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.assertEqual(self.film_problems(film | {"scenes": [scene(clip={"file": clip})]}), [])
        licenses = [note for note in warnings(project) if "license" in note]
        advice = "put it back, run `reels assets scan` and fill in its license"
        self.assertEqual(licenses, [f"film.json: {names[1]} has no license in an asset manifest, {advice}"])

    def test_overlapping_texts_give_a_warning(self) -> None:
        self.enterContext(contextlib.chdir(self.project))
        self.configure(duration_s=15)
        touch(self.project / "Main.ttf", tiny_font("AB"))
        film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        first, scene_text = scene(end=4, size=100, y=800), {"text": "A", "align": "right", "y": 800}
        cases = {
            "same time and height": (
                [scene(end=4, size=100, y=800)],
                ["1 and scene 2: the texts overlap from 0 to 4 s"],
            ),
            "a shared part of a second": (
                [scene(start=3.5, end=9, size=100, y=899)],
                ["1 and scene 2: the texts overlap from 3.5 to 4 s"],
            ),
            "smaller text inside": ([scene(end=1, size=20, y=850)], ["1 and scene 2: the texts overlap from 0 to 1 s"]),
            "second line": ([scene(size=100, y=700, text="A\nB")], ["1 and scene 2: the texts overlap from 0 to 2 s"]),
            "not only neighbours": (
                [scene(size=50, y=900), scene(start=1, size=60, y=880)],
                ["1 and scene 3", "2 and scene 3"],
            ),
            "right below": ([scene(end=4, size=100, y=900)], []),
            "right above": ([scene(end=4, size=100, y=700)], []),
            "one after the other": ([scene(start=4, end=8, size=100, y=800)], []),
            "between two lines": ([scene(size=100, y=680, text="A\n\nB")], []),
            "left next to it": ([scene(size=100, y=800, align="left")], []),
            "too long for the left side": (
                [scene(size=100, y=800, align="left", text="A" * 14)],
                ["1 and scene 2: the texts overlap from 0 to 2 s"],
            ),
            "texts of one scene": (
                [{"start": 5, "end": 9, "texts": [scene_text, scene_text | {"start": 7}, scene_text | {"y": 400}]}],
                ["2, text 1 and scene 2, text 2: the texts overlap from 7 to 9 s"],
            ),
        }
        for name, (others, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.film_problems(film | {"scenes": [first, *others]}), [])
                notes = warnings(self.project)
                self.assertEqual(len(notes), len(expected), notes)
                for note, part in zip(notes, expected, strict=True):
                    self.assertTrue(note.startswith("film.json: scene ") and part in note, note)

    def test_wrong_fps_and_format_are_reported(self) -> None:
        errors = validate_config(default_config("reel") | {"fps": 29, "format": "3:4"})
        choices = ("format must be one of: 9:16, 4:5, 1:1, 16:9", "fps must be one of: auto, 24, 25, 30, 50, 60")
        self.assertEqual(errors, [f"reel.json: {choice}" for choice in choices])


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

    def test_buttons_at_a_side_count_for_their_platform(self) -> None:
        wide = [Element("text", 100, 830)]
        left = "text: left edge at 100 px, minimum is 130 px"
        for name, limit in (("snapchat", 918), ("pinterest", 885)):
            right = f"text: right edge at 930 px, {name} covers everything right of {limit} px"
            self.assertEqual(violations(wide, platform=PLATFORMS[name]), [left, right])
        for name in ("all", "instagram", "facebook", "x"):
            self.assertEqual(violations(wide, platform=PLATFORMS[name]), [left])

    def test_zones_that_a_platform_does_not_publish_belong_to_the_apps(self) -> None:
        for name, app in (("all", "the apps cover"), ("linkedin", "the apps cover"), ("facebook", "facebook covers")):
            with self.subTest(name):
                found = covered([Element("text", 130, 820, 200, 100)], PLATFORMS[name])
                self.assertEqual(len(found), 1)
                self.assertIn(f"{app} everything above", found[0])

    def test_elements_without_a_height_are_not_checked_vertically(self) -> None:
        self.assertEqual(covered([Element("title", 130, 820)], PLATFORMS["all"]), [])


if __name__ == "__main__":
    unittest.main()
