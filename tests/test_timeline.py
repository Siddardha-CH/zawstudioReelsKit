import contextlib
import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest import mock

from reelskit.film.soundtrack import Track
from reelskit.film.spec import FilmSpec
from reelskit.motion.camera import MotionError
from reelskit.motion.spec import MotionSpec
from reelskit.project import beats, captions
from reelskit.project.beats import BeatFile
from reelskit.project.captions import Caption
from reelskit.project.timeline import Beats, Timeline, load_beats, read_timeline
from reelskit.schema import SpecError
from reelskit.sound.cues import Cue, CueWarning
from reelskit.sound.levels import Hit, Levels
from support import film_spec, scene, touch

PROJECT = Path("work/projects/reel")
LEVELS = Levels((-30.0,) * 100 + (-5.0,) * 100, (-30.0,) * 100 + (-10.0,) * 100)
CUTS = b"frame:59 pts:59\nlavfi.scd.time=2\nframe:299 pts:299\nlavfi.scd.time=15\n"
MOTION = MotionSpec(f"{PROJECT.as_posix()}/film/index.html", 15, score=f"{PROJECT.as_posix()}/film/score.py")


class BeatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "beats.json"

    def test_times_are_read_and_the_other_fields_are_left_alone(self) -> None:
        self.file.write_text('{"file": "a.wav", "bpm": 120.0, "beats": [0.5, 1], "bars": [0.5]}', encoding="utf-8")
        self.assertEqual(load_beats(self.file), Beats((0.5, 1), (0.5,)))

    def test_file_of_reels_beats_is_read(self) -> None:
        project = self.file.parent
        (project / "data").mkdir()
        beats.save(project, BeatFile("music.wav", 120, (0.5, 1), (0.5,)))
        self.assertEqual(load_beats(beats.path_of(project)), Beats((0.5, 1), (0.5,)))

    def test_wrong_times_are_named(self) -> None:
        self.file.write_text('{"beats": [1, "a"], "bars": 2}', encoding="utf-8")
        with self.assertRaises(SpecError) as caught:
            load_beats(self.file)
        self.assertEqual(
            caught.exception.problems, ["beats.json: beats item 2 must be a number", "beats.json: bars must be a list"]
        )


class TimelineTests(unittest.TestCase):
    """Reads projects whose files have a known age. Only ffmpeg and the score are replaced."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        module = "reelskit.project.timeline"
        self.enterContext(mock.patch(f"{module}.require_ffmpeg"))
        self.measure = self.enterContext(mock.patch(f"{module}.measure", return_value=LEVELS))
        self.has_sound = self.enterContext(mock.patch(f"{module}.has_sound", return_value=True))
        self.ffmpeg = self.enterContext(mock.patch(f"{module}.run_ffmpeg", return_value=CUTS))
        self.parts = self.enterContext(mock.patch("reelskit.film.clips.read_parts", return_value=[]))
        self.compose = self.enterContext(mock.patch(f"{module}.compose_score"))
        self.compose.side_effect = lambda spec, root, target, cues: target
        self.cues = self.enterContext(mock.patch(f"{module}.read_cues", return_value=()))
        for name in ("data/motion.json", "data/film.json", "film/index.html", "film/film.js", "film/score.py"):
            self.save(name, age=100)

    def save(self, name: str, age: float, content: str = "") -> Path:
        path = PROJECT / name
        touch(path, content.encode())
        os.utime(path, (1_000_000 - age, 1_000_000 - age))
        return path

    def read(self, spec: MotionSpec | FilmSpec = MOTION) -> Timeline:
        name = "motion.json" if isinstance(spec, MotionSpec) else "film.json"
        return read_timeline(PROJECT, PROJECT / "data" / name, spec)

    def test_finished_film_gives_the_sound_and_the_scene_changes(self) -> None:
        film = self.save("out/reel.mp4", age=50)
        timeline = self.read()
        self.measure.assert_called_once_with(film, 15)
        self.assertEqual(timeline.sound_source, "read from the finished film reel.mp4")
        self.assertEqual(timeline.change_source, "found in the finished film reel.mp4")
        self.assertEqual(timeline.changes, (2,))
        self.assertEqual((timeline.name, timeline.duration, timeline.texts), ("reel", 15, {}))
        self.assertEqual([hit.time for hit in timeline.hits], [1])
        self.assertIsInstance(timeline.hits[0], Hit)

    def test_missing_film_takes_the_sound_from_the_project(self) -> None:
        timeline = self.read()
        self.assertEqual(self.measure.call_args.args[0].name, "sound.wav")
        self.assertEqual(timeline.sound_source, "made from the project, because reel.mp4 is missing")
        self.assertIsNone(timeline.changes)
        self.assertEqual(timeline.change_source, "unknown, because reel.mp4 is missing")

    def test_changed_score_makes_only_the_sound_of_the_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save("film/tune.py", age=10)
        timeline = self.read()
        self.assertEqual(timeline.sound_source, "made from the project, because reel.mp4 is older than the project")
        self.assertEqual(timeline.changes, (2,))

    def test_changed_page_makes_only_the_picture_of_the_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save("film/film.js", age=10)
        timeline = self.read()
        self.assertEqual(timeline.sound_source, "read from the finished film reel.mp4")
        self.assertEqual(timeline.change_source, "unknown, because reel.mp4 is older than the project")

    def test_changed_file_outside_the_project_makes_its_part_of_the_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save(
            "film/index.html",
            100,
            "<img src='/work/assets/photo.png'><script>clip('/work/assets/walk.mp4', '/work/assets/a.lottie')</script>",
        )
        self.save("film/score.py", 100, 'SONG = "work/assets/song.wav"')
        for name, old_sound, old_picture in (
            ("photo.png", False, True),
            ("a.lottie", False, True),
            ("song.wav", True, False),
            ("walk.mp4", True, True),
            ("other.png", False, False),
        ):
            with self.subTest(name=name):
                path = self.save(f"../../assets/{name}", age=10)
                timeline = self.read()
                self.assertEqual("older than the project" in timeline.sound_source, old_sound)
                self.assertEqual(timeline.changes is None, old_picture)
                path.unlink()

    def test_changed_data_makes_the_whole_film_old_and_new_beats_do_not(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save("data/beats.json", 10, '{"beats": [1]}')
        self.assertEqual(self.read().changes, (2,))
        self.save("data/timeline.json", age=10)
        timeline = self.read()
        self.assertIn("older than the project", timeline.sound_source)
        self.assertIsNone(timeline.changes)

    def test_results_and_compiled_python_do_not_make_a_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save("out/wave.png", age=10)
        self.save("__pycache__/score.pyc", age=10)
        self.save("index.html", age=100)
        timeline = self.read(replace(MOTION, page=f"{PROJECT.as_posix()}/index.html"))
        self.assertEqual(timeline.changes, (2,))

    def test_text_film_knows_its_scenes_without_a_finished_film(self) -> None:
        timeline = self.read(film_spec())
        self.assertEqual(timeline.changes, (4, 10))
        self.assertEqual(timeline.change_source, "written in film.json")
        self.assertEqual(timeline.texts, {"scenes": [Caption(0, 4, "ZAWStudio"), Caption(4, 10, "Service 1")]})
        self.assertIn("sine=frequency=110", " ".join(map(str, self.ffmpeg.call_args.args)))

    def test_newer_recording_makes_the_sound_of_a_text_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        kept, newer = self.save("kept.wav", age=100), self.save("newer.wav", age=10)
        own, music, clip = ({"file": file.as_posix()} for file in (newer, kept, newer))
        track, self.parts.return_value = Track(kept, "volume=1"), ["part"]
        for changes in (
            {"audio": own},
            {"voice": own, "music": music},
            {"voice": music, "music": own},
            {"scenes": [scene(clip=clip)]},
        ):
            spec = film_spec(**changes)
            self.save("data/film.json", 100, json.dumps(changes))
            with (
                self.subTest(changes=changes),
                mock.patch("reelskit.project.timeline.soundtrack", return_value=nullcontext(track)) as soundtrack,
            ):
                timeline = self.read(spec)
                soundtrack.assert_called_once_with(spec, Path.cwd(), ["part"])
                self.assertIn("older than the project", timeline.sound_source)
                self.assertIn("[0:a:0]volume=1[aout]", self.ffmpeg.call_args.args)

    def test_every_text_and_the_own_captions_of_a_text_film_are_shown(self) -> None:
        spoken = [Caption(1, 2, "Zażółć")]
        captions.save(PROJECT / "data/captions.json", [Caption(3, 4, "another file")])
        captions.save(PROJECT / "data/spoken.json", spoken)
        blocks = [{"text": "Zawsze", "size": 90, "y": 500}, {"text": "blisko", "size": 90, "y": 900, "start": 2}]
        timeline = self.read(
            film_spec(
                scenes=[
                    {"start": 0, "end": 1, "clip": {"file": "work/assets/video/walk.mp4"}},
                    {"start": 1, "end": 4, "texts": blocks},
                ],
                captions={"file": (PROJECT / "data/spoken.json").as_posix()},
            )
        )
        shown = [Caption(1, 4, "Zawsze"), Caption(2, 4, "blisko")]
        self.assertEqual(timeline.texts, {"scenes": shown, "captions": spoken})

    def test_captions_and_beats_are_read_from_the_data_folder(self) -> None:
        spoken = [Caption(1, 2, "Zażółć")]
        captions.save(PROJECT / "data/captions.json", spoken)
        touch(PROJECT / "data/beats.json", b'{"beats": [0.5]}')
        timeline = self.read()
        self.assertEqual(timeline.texts, {"captions": spoken})
        self.assertEqual(timeline.beats, Beats((0.5,)))

    def test_cues_of_the_page_are_heard_and_shown(self) -> None:
        cues = self.cues.return_value = (Cue(1, "whoosh"), Cue(2.5, "bell", 0.5))
        for spec in (MOTION, replace(MOTION, score=None)):
            with self.subTest(score=spec.score):
                self.assertEqual(
                    self.read(spec).texts, {"cues": [Caption(1, 1.1, "whoosh"), Caption(2.5, 2.6, "bell")]}
                )
                self.assertEqual(self.compose.call_args.args[3], cues)

    def test_changed_page_with_cues_makes_also_the_sound_of_the_film_old(self) -> None:
        self.save("out/reel.mp4", age=50)
        self.save("film/film.js", age=10)
        self.cues.return_value = (Cue(1, "whoosh"),)
        self.assertIn("older than the project", self.read().sound_source)

    def test_page_that_does_not_open_leaves_the_sound_of_the_score(self) -> None:
        self.cues.side_effect = MotionError("the film page did not start: scene is not defined")
        with self.assertWarnsRegex(CueWarning, "^the cues of the film page were not read, .+: scene is not defined$"):
            self.assertEqual(self.read().texts, {})
        with self.assertRaises(MotionError):
            self.read(replace(MOTION, score=None))

    def test_film_without_sound_is_refused(self) -> None:
        silent = replace(MOTION, score=None)
        with self.assertRaisesRegex(ValueError, r"motion\.json has no score, .+, and the page has no cue\(\)$"):
            self.read(silent)
        self.cues.return_value, self.compose.side_effect = (Cue(1, "woosh"),), lambda *_: None
        with self.assertRaisesRegex(ValueError, "none of the cues in its page can be heard$"):
            self.read(silent)
        self.save("out/reel.mp4", age=50)
        self.has_sound.return_value = False
        with self.assertRaisesRegex(ValueError, r"no sound to show: .*reel\.mp4 has no sound track"):
            self.read()

    def test_composition_without_an_up_to_date_film_asks_for_a_render(self) -> None:
        spec = film_spec(composition=f"{PROJECT.as_posix()}/film/index.html", scenes=[])
        with self.assertRaisesRegex(ValueError, r"reel\.mp4 is missing, .*run `reels render` first"):
            self.read(spec)
        self.save("out/reel.mp4", age=50)
        self.assertEqual(self.read(spec).changes, (2,))

    def test_missing_package_names_the_command_that_installs_it(self) -> None:
        self.compose.side_effect = ModuleNotFoundError("No module named 'numpy'", name="numpy")
        with self.assertRaisesRegex(RuntimeError, r"^missing package: numpy\. Run: "):
            self.read()


if __name__ == "__main__":
    unittest.main()
