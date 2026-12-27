import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.profiles import PLATFORMS
from reelskit.motion.spec import MotionSpec
from reelskit.project import workspace
from reelskit.project.config import check_project, default_config, warnings
from reelskit.project.loudness_target import (
    after_volume,
    finished_target,
    loudness_target,
    planned_target,
    project_of,
    with_target,
)
from reelskit.project.results_owner import claim
from reelskit.schema import SpecError
from reelskit.sound.target import LoudnessTarget
from support import film_spec, scene, touch

FILM: dict[str, Any] = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
FILM |= {"scenes": [scene(end=4)]}
UNUSED = 'reel.json: loudness_lufs has no effect, write "target_lufs": -16 instead of it'


class ProjectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.project = workspace.PROJECTS / "reel"
        for name in ("Main.ttf", "song.wav", "page.html", "score.py"):
            touch(self.project / "film" / name)
        self.write("reel", default_config("reel") | {"duration_s": 4})

    def write(self, name: str, content: Mapping[str, Any] | None) -> None:
        path = self.project / "data" / f"{name}.json"
        if content is None:
            path.unlink(missing_ok=True)
        else:
            touch(path, json.dumps(content).encode())

    def file(self, name: str) -> str:
        return (self.project / "film" / name).as_posix()

    def set_film(self, **changes: Any) -> None:
        self.write("film", FILM | {"font": self.file("Main.ttf")} | changes)

    def set_animation(self, **changes: Any) -> None:
        self.write("film", None)
        self.write("motion", {"page": self.file("page.html"), "duration": 4} | changes)

    def set_reel(self, **changes: Any) -> None:
        self.write("reel", default_config("reel") | {"duration_s": 4} | changes)


class OrderTests(ProjectTestCase):
    def test_first_place_that_holds_a_target_wins(self) -> None:
        loud = replace(PLATFORMS["tiktok"], target_lufs=-12.0, tolerance_lu=2.0)
        self.enterContext(mock.patch.dict(PLATFORMS, {"tiktok": loud}))
        steps: tuple[tuple[dict[str, Any], dict[str, Any], LoudnessTarget], ...] = (
            ({}, {}, LoudnessTarget(-14, "default")),
            ({}, {"platform": "youtube"}, LoudnessTarget(-14, "default")),
            ({}, {"platform": "tiktok"}, LoudnessTarget(-12, "from the platform tiktok", 2)),
            ({}, {"platform": "tiktok", "target_lufs": -16}, LoudnessTarget(-16, "from reel.json", 2)),
            ({}, {"target_lufs": None}, LoudnessTarget(-14, "default")),
            ({"target_lufs": -18}, {"target_lufs": -16}, LoudnessTarget(-18, "from {}", 1)),
            ({"target_lufs": -18}, {}, LoudnessTarget(-18, "from {}", 1)),
            ({"audio_lufs": -20}, {"target_lufs": -16}, LoudnessTarget(-20, "from {}", 1)),
        )
        for name, write in (("film.json", self.set_film), ("motion.json", self.set_animation)):
            for film, reel, expected in steps:
                with self.subTest(name, film=film, reel=reel):
                    write(**film)
                    self.set_reel(**reel)
                    found = loudness_target(self.project)
                    self.assertEqual(found, replace(expected, source=expected.source.format(name)))

    def test_project_without_a_film_or_settings_has_the_default(self) -> None:
        self.assertEqual(loudness_target(self.project), LoudnessTarget())
        self.assertIsNone(planned_target(self.project))
        self.write("reel", None)
        self.assertEqual(loudness_target(self.project), LoudnessTarget())

    def test_wrong_settings_are_an_error_and_never_the_default(self) -> None:
        for reel in ({"target_lufs": -3}, {"target_lufs": "-16"}, {"platform": "radio"}):
            self.set_reel(**reel)
            with self.subTest(reel=reel), self.assertRaisesRegex(SpecError, "^reel.json: "):
                loudness_target(self.project)

    def test_volume_lowers_the_target_of_the_finished_film(self) -> None:
        self.set_reel(target_lufs=-16)
        self.set_film(audio={"file": self.file("song.wav"), "volume": 0.5})
        found = finished_target(self.project)
        self.assertAlmostEqual(found.lufs, -22.02, delta=0.01)
        self.assertEqual(found.source, "from reel.json, lowered by its volume")
        full = film_spec(audio={"file": "song.wav"})
        self.assertEqual(after_volume(LoudnessTarget(), full), LoudnessTarget())

    def test_only_a_film_with_sound_has_a_planned_target(self) -> None:
        self.set_animation()
        self.assertIsNone(planned_target(self.project))
        self.set_animation(score=self.file("score.py"))
        self.assertEqual(planned_target(self.project), LoudnessTarget())


class FilmTests(unittest.TestCase):
    def test_film_gets_a_chosen_target_and_stays_the_same_without_one(self) -> None:
        for spec in (film_spec(audio_lufs=-18), MotionSpec("a.html", 3)):
            with self.subTest(type(spec).__name__):
                self.assertIs(with_target(spec, LoudnessTarget()), spec)
                changed = with_target(spec, LoudnessTarget(-16, "from reel.json"))
                self.assertEqual((changed.lufs, changed.chosen_lufs, changed.loudness_problems()), (-16, -16, []))


class ProjectOfTests(ProjectTestCase):
    def test_project_is_found_from_its_out_folder(self) -> None:
        out = touch(self.project / "out" / "reel.mp4").parent
        for film in (out / "reel.mp4", out / "versions" / "reel-v01.mp4", Path.cwd() / out / "reel.mp4"):
            with self.subTest(film=film):
                found = project_of(film)
                self.assertTrue(found and found.samefile(self.project))
        with contextlib.chdir(out):
            self.assertTrue(project_of(Path("reel.mp4")))
        for film in (Path("reel.mp4"), self.project / "film" / "song.wav", Path("out/reel.mp4")):
            with self.subTest(film=film):
                self.assertIsNone(project_of(film))

    def test_film_in_the_output_of_the_defaults_belongs_to_its_project(self) -> None:
        touch(Path("reels.toml"), b'output = "films"')
        for film in ("films/reel/reel.mp4", "films/reel/versions/reel-v01.mp4"):
            self.assertEqual(project_of(Path(film)), self.project)
        self.assertIsNone(project_of(Path("films/other/other.mp4")))
        touch(Path("shop/reel/data/reel.json"))
        claim(Path("films/reel"), Path("shop/reel"))
        self.assertEqual(project_of(Path("films/reel/reel.mp4")), Path("shop/reel").resolve())

    def test_film_in_the_output_names_a_project_outside_the_usual_folder(self) -> None:
        project, film = Path("clients/bakery"), Path("films/bakery/versions/bakery.mp4")
        touch(project / "data" / "reel.json", b"{}")
        touch(film)
        self.assertIsNone(project_of(film))
        claim(Path("films/bakery"), project)
        self.assertEqual(project_of(film), project.resolve())
        project.rename("clients/cafe")
        self.assertIsNone(project_of(film))


class CheckTests(ProjectTestCase):
    def check(self, *options: str) -> tuple[int, str]:
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = main(["check", str(self.project), *options])
        return code, output.getvalue() + errors.getvalue()

    def test_check_prints_the_target_and_gives_it_to_programs(self) -> None:
        self.set_film()
        self.assertIn("[OK] loudness target -14 LUFS (default)\n", self.check()[1])
        self.set_reel(target_lufs=-16)
        self.assertIn("[OK] loudness target -16 LUFS (from reel.json)\n", self.check()[1])
        data = json.loads(self.check("--json")[1])["data"]
        found = (data["target_lufs"], data["target_source"], data["tolerance_lu"], data["reel"]["target_lufs"])
        self.assertEqual(found, (-16, "from reel.json", 1, -16))

    def test_check_of_a_silent_film_has_no_target(self) -> None:
        self.set_animation()
        code, output = self.check()
        self.assertEqual((code, "loudness" in output), (0, False))
        self.assertIsNone(json.loads(self.check("--json")[1])["data"]["target_lufs"])

    def test_target_outside_the_range_fails_in_every_file(self) -> None:
        for name, write in (("film", self.set_film), ("motion", self.set_animation), ("reel", self.set_reel)):
            write(target_lufs=0)
            code, output = self.check()
            with self.subTest(name):
                self.assertEqual(code, 1)
                self.assertIn(f"[FAIL] {name}.json: target_lufs must be from -70 to -5, not 0", output)
                self.assertNotIn("loudness target", output)

    def test_changed_old_field_is_a_warning_until_the_new_one_is_set(self) -> None:
        self.set_film()
        for reel, notes in (
            ({"loudness_lufs": -14}, []),
            ({"loudness_lufs": -16, "target_lufs": -16}, []),
            ({"loudness_lufs": -16}, [UNUSED]),
        ):
            with self.subTest(reel=reel):
                self.set_reel(**reel)
                self.assertEqual(check_project(self.project), [])
                self.assertEqual([note for note in warnings(self.project) if "lufs" in note], notes)


if __name__ == "__main__":
    unittest.main()
