import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from reelskit.cli.app import main
from reelskit.film.cuts import Change, changes, late, plan, rewrite, second
from reelskit.film.spec import FilmSpec
from reelskit.project import beats
from reelskit.project.beats import BeatFile
from reelskit.standards import FRAME_RATES, SNAP_LIMIT_S
from support import film_spec, scene, tiny_font, touch


def film(*times: float, texts: Sequence[str] = ("A", "B", "C", "D"), fps: int = 30, **changed: Any) -> FilmSpec:
    """Return a film whose scenes follow each other without gaps and change at ``times``."""
    scenes = [
        scene(start=start, end=end, text=text) | changed
        for start, end, text in zip((0, *times), (*times, 8), texts, strict=False)
    ]
    return film_spec(duration_s=8, fps=fps, scenes=scenes)


def new_times(spec: FilmSpec, found: Sequence[float], limit: float = SNAP_LIMIT_S) -> list[float]:
    return [round(move.frame / spec.fps, 3) for move in plan(spec, found, limit)]


class ChangeTests(unittest.TestCase):
    def test_edges_in_the_same_frame_are_one_change(self) -> None:
        spec = film_spec(duration_s=8, scenes=[scene(end=2), scene(start=2, end=5), scene(start=4.5, end=8)])
        self.assertEqual(
            changes(spec),
            [Change(60, ((0, "end"), (1, "start"))), Change(135, ((2, "start"),)), Change(150, ((1, "end"),))],
        )
        self.assertEqual(str(changes(spec)[0]), "scene 1 ends, scene 2 starts")

    def test_distance_has_a_side(self) -> None:
        self.assertAlmostEqual(late(33, [0.5, 1, 1.5], 30), 0.1)
        self.assertAlmostEqual(late(42, [0.5, 1, 1.5], 30), -0.1)


class PlanTests(unittest.TestCase):
    def test_change_moves_to_the_nearest_beat_within_the_limit(self) -> None:
        self.assertEqual(SNAP_LIMIT_S, 0.25)
        for beat, expected in ((2.1, 2.1), (1.75, 1.75), (2.25, 2.25), (2.3, 2), (1.7, 2)):
            with self.subTest(beat):
                self.assertEqual(new_times(film(2, fps=60), [beat]), [expected])
        self.assertEqual(plan(film(2), [2.3], 0.25)[0].obstacle, "no beat within the limit")
        self.assertEqual(new_times(film(2), [2.3], limit=0.3), [2.3])

    def test_scene_keeps_the_time_to_read_its_text(self) -> None:
        spec = film(2, texts=("a" * 38, "B"))
        self.assertEqual(new_times(spec, [1.8, 2.2]), [2.2])
        self.assertEqual(new_times(spec, [1.9, 2.2]), [1.9])
        self.assertEqual(plan(spec, [1.8], 0.25)[0].obstacle, "scene 1 would be too short to read")

    def test_scene_that_is_already_too_short_may_only_grow(self) -> None:
        spec = film(2, texts=("a" * 100, "B"))
        self.assertEqual(new_times(spec, [1.9]), [2])
        self.assertEqual(new_times(spec, [2.1]), [2.1])

    def test_scene_keeps_its_own_fade(self) -> None:
        self.assertEqual(new_times(film(2, fade_s=1.95), [1.9]), [2])
        self.assertEqual(new_times(film(2, fade_s=1.8), [1.9]), [1.9])

    def test_order_of_the_changes_is_kept(self) -> None:
        self.assertEqual(new_times(film(2, 2.2), [2.1]), [2.1, 2.2])
        self.assertEqual(new_times(film(2, 2.1), [2.1]), [2, 2.1])
        self.assertIn("another change", plan(film(2, 2.1), [2.1], 0.25)[0].obstacle)
        self.assertEqual(new_times(film(0.1, 7.9), [0, 8]), [0.1, 7.9])

    def test_moved_changes_are_within_one_frame_of_a_beat(self) -> None:
        found = [round(0.13 + index * 60 / 97.3, 3) for index in range(12)]
        for fps in FRAME_RATES:
            spec = film(1.9, 4.05, 6.4, fps=fps)
            text = json.dumps({"scenes": [{"start": piece.start, "end": piece.end} for piece in spec.scenes]})
            times = json.loads(rewrite(text, plan(spec, found, 0.35), fps))["scenes"]
            moved = film(*(piece["start"] for piece in times[1:]), fps=fps)
            with self.subTest(fps=fps):
                self.assertEqual([piece["end"] for piece in times], [*(piece["start"] for piece in times[1:]), 8])
                self.assertEqual(len(changes(moved)), 3)
                for change in changes(moved):
                    self.assertLessEqual(abs(late(change.frame, found, fps)), 1 / fps)

    def test_saved_time_gives_the_same_frame_again(self) -> None:
        for fps in FRAME_RATES:
            frames = range(1, 8 * fps)
            self.assertEqual([changes(film(second(frame, fps), fps=fps))[0].frame for frame in frames], list(frames))


class RewriteTests(unittest.TestCase):
    def test_only_the_numbers_of_moved_changes_differ(self) -> None:
        text = (
            '\ufeff{ "note": "end: 2, \\"start\\": 2", "limits": [-1.5e+2, 2],\r\n'
            '  "scenes": [ {"start":0,"end": 2.0, "text":"2", "own": 2},\r\n'
            '\t{ "end": 8, "start" : 2.0 }]}\r\n'
        )
        expected = text.replace('"end": 2.0,', '"end": 2.2,').replace('"start" : 2.0', '"start" : 2.2')
        self.assertEqual(rewrite(text, plan(film(2), [2.2], 0.25), 30), expected)
        self.assertEqual(rewrite(text, plan(film(2), [2], 0.25), 30), text)


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.run_reels("init", "demo")
        self.project = Path("work/projects/demo")
        self.data = self.project / "data"
        (self.data / "motion.json").unlink()
        touch(Path("Main.ttf"), tiny_font("ABC"))
        touch(Path("song.mp3"))
        self.film: dict[str, Any] = {
            "duration_s": 8,
            "fps": 30,
            "size": [1080, 1920],
            "background": "#000000",
            "font": "Main.ttf",
            "audio": {"file": "song.mp3"},
            "scenes": [
                {"start": start, "end": end, "text": text, "size": 90, "y": 800}
                for start, end, text in ((0, 1.9, "A"), (1.9, 5, "B"), (5, 8, "C"))
            ],
        }
        self.text = json.dumps(self.film, indent=4)
        touch(self.data / "film.json", self.text.encode())
        beats.save(self.project, BeatFile("song.mp3", 60, (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0), (1.0, 5.0)))

    def run_reels(self, *arguments: str, code: int = 0) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(output):
            self.assertEqual(main(list(arguments)), code, output.getvalue())
        return output.getvalue()

    def copies(self) -> list[str]:
        return sorted(path.name for path in self.data.glob("film.json.*"))

    def test_check_shows_the_distance_of_every_change(self) -> None:
        output = self.run_reels("check", str(self.project), "--beats")
        self.assertRegex(output, r"1\.900 +scene 1 ends, scene 2 starts +100 ms \(3\.0 frames\) early\n")
        self.assertRegex(output, r"5\.000 +scene 2 ends, scene 3 starts +0 ms \(0\.0 frames\)\n")
        self.assertIn("1 of 2 scene changes are within one frame of a beat at 30 fps", output)
        self.assertNotIn("nearest beat", self.run_reels("check", str(self.project)))

    def test_plan_is_written_only_after_a_confirmation(self) -> None:
        output = self.run_reels("beats", str(self.project), "--snap")
        self.assertRegex(output, r"1\.900 +2\.000 +scene 1 ends, scene 2 starts +moves \+100 ms \(\+3 frames\)")
        self.assertIn("Add --yes to write it", output)
        self.assertEqual(((self.data / "film.json").read_text(encoding="utf-8"), self.copies()), (self.text, []))

        self.assertIn("the old file is film.json.bak1", self.run_reels("beats", str(self.project), "--snap", "--yes"))
        self.assertEqual((self.data / "film.json").read_text(encoding="utf-8"), self.text.replace("1.9", "2"))
        self.assertEqual((self.data / "film.json.bak1").read_text(encoding="utf-8"), self.text)
        self.assertIn("2 of 2 scene changes", self.run_reels("check", str(self.project), "--beats"))

        self.assertIn("Nothing to move", self.run_reels("beats", str(self.project), "--snap", "--yes"))
        self.assertEqual(self.copies(), ["film.json.bak1"])

    def test_older_copy_is_never_replaced(self) -> None:
        touch(self.data / "film.json.bak1", b"first")
        self.run_reels("beats", str(self.project), "--snap", "--yes")
        self.assertEqual(self.copies(), ["film.json.bak1", "film.json.bak2"])
        self.assertEqual((self.data / "film.json.bak1").read_bytes(), b"first")

    def test_limit_can_be_changed(self) -> None:
        output = self.run_reels("beats", str(self.project), "--snap", "--limit", "0.05")
        self.assertIn("stays, no beat within the limit", output)
        self.assertIn(
            "above 0 seconds, not 0", self.run_reels("beats", str(self.project), "--snap", "--limit", "0", code=2)
        )

    def test_beats_of_another_track_give_a_warning(self) -> None:
        beats.save(self.project, BeatFile("old.mp3", 60, (2.0,), ()))
        for command in (("check", "--beats"), ("beats", "--snap")):
            output = self.run_reels(command[0], str(self.project), command[1])
            self.assertIn("[WARN] beats.json is made from old.mp3, but the film plays song.mp3", output)

    def test_beats_from_before_a_new_start_of_the_track_give_a_warning(self) -> None:
        self.film["audio"]["start_s"] = 0.25
        touch(self.data / "film.json", json.dumps(self.film).encode())
        warning = "[WARN] beats.json counts song.mp3 from 0 s, but the film plays it from 0.25 s: run `reels beats "
        for saved, expected in ((0, True), (0.25, False), (None, False)):
            beats.save(self.project, BeatFile("song.mp3", 60, (2.0,), (), saved))
            for command in (("check", "--beats"), ("beats", "--snap")):
                with self.subTest(saved=saved, command=command):
                    output = self.run_reels(command[0], str(self.project), command[1])
                    self.assertEqual((warning in output, "[WARN] beats.json" in output), (expected, expected))

    def test_animated_film_is_explained(self) -> None:
        self.run_reels("init", "animated")
        project = "work/projects/animated"
        beats.save(Path(project), BeatFile("song.mp3", 60, (1.0,), ()))
        message = "the scenes of this film are in its page, not in film.json: read data/beats.json there instead"
        self.assertIn(message, self.run_reels("check", project, "--beats", code=2))
        self.assertIn(message, self.run_reels("beats", project, "--snap", code=2))


if __name__ == "__main__":
    unittest.main()
