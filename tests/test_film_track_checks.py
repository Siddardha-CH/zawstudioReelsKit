import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.film.track_checks import track_notes, track_problems
from support import film_spec, scene, touch

NAMES = ("hook", "menu", "end")
SCENES = [scene(start=start, end=start + 2, name=name) for start, name in zip((0, 2, 4), NAMES, strict=True)]
BELL = "music/bell.wav"


def track(**changes: Any) -> dict[str, Any]:
    return {"file": BELL, "role": "effect"} | changes


class TrackCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / BELL)
        self.which = self.enterContext(mock.patch("shutil.which", return_value="ffprobe"))
        self.length = self.enterContext(mock.patch("reelskit.film.soundtrack._length", return_value=1.5))

    def problems(self, *tracks: dict[str, Any], **changes: Any) -> list[str]:
        return track_problems(
            film_spec(**{"duration_s": 6, "scenes": SCENES, "tracks": list(tracks)} | changes), self.root
        )

    def notes(self, *tracks: dict[str, Any]) -> list[str]:
        return track_notes(film_spec(duration_s=6, scenes=SCENES, tracks=list(tracks)), self.root)


class ProblemTests(TrackCase):
    def test_correct_tracks_have_no_problems(self) -> None:
        tied = (track(scene=name, at=at) for name, at in (("hook", 0), ("menu", -2), ("end", 1.9)))
        self.assertEqual(self.problems(*tied, track(at=5.9), track(role="music", fade_in_s=3, fade_out_s=3)), [])
        self.assertEqual(self.problems(scenes=[scene(), scene()]), [])

    def test_unknown_scene_gets_the_nearest_name_or_all_of_them(self) -> None:
        for name, changes, advice in (
            ("mneu", {}, "did you mean 'menu'?"),
            ("Menu", {}, "did you mean 'menu'?"),
            ("price", {}, "the names are: hook, menu, end"),
            ("", {}, "the names are: hook, menu, end"),
            ("menu", {"scenes": [scene()]}, 'add "name": "menu" to the scene that the sound follows'),
        ):
            with self.subTest(name):
                problem = f"track 2: no scene has the name '{name}', {advice}"
                self.assertEqual(self.problems(track(), track(scene=name), **changes), [problem])

    def test_scenes_need_different_names(self) -> None:
        scenes = [scene(name=name) for name in ("menu", "hook", "menu", "", "", "menu")]
        problem = "scenes 1 and 3 and 6 have the same name 'menu', give each scene its own"
        self.assertEqual(self.problems(scenes=scenes), [problem])

    def test_sound_starts_inside_the_film(self) -> None:
        for changes, problem in (
            ({"scene": "menu", "at": -2.5}, "starts 0.5 s before the film, raise at to -2 or more"),
            ({"at": 6}, "starts at 6 s, but the film ends at 6 s, choose a lower at"),
            ({"scene": "end", "at": 3}, "starts at 7 s, but the film ends at 6 s, choose a lower at"),
            ({"at": 4, "fade_in_s": 1, "fade_out_s": 1.5}, "the fades are longer than the rest of the film"),
        ):
            with self.subTest(problem):
                self.assertEqual(self.problems(track(**changes)), [f"track 1: {problem}"])

    def test_file_must_exist_and_have_sound_after_its_start(self) -> None:
        missing = "missing music file: none.wav (put it in work/assets/music)"
        self.assertEqual(self.problems(track(file="none.wav", role="music")), [f"track 1: {missing}"])
        self.assertEqual(self.problems(track(start_s=1.4)), [])
        self.assertEqual(self.problems(track(start_s=1.5)), [f"track 1: start_s is 1.5, but {BELL} lasts 1.5 s"])
        self.length.side_effect = ValueError("cannot read any sound from bell.wav")
        self.assertEqual(self.problems(track()), ["track 1: cannot read any sound from bell.wav"])

    def test_every_problem_is_reported_at_once(self) -> None:
        found = self.problems(track(at=9, file="none.wav"), track(scene="x", start_s=9))
        self.assertEqual([problem[:8] for problem in found], ["track 1:"] * 2 + ["track 2:"] * 2)


class NoteTests(TrackCase):
    def test_voice_and_effect_that_the_film_cuts_off_are_named(self) -> None:
        note = f"the film ends 0.50 s before the end of {BELL}, start it earlier, or add fade_out_s"
        for role in ("voice", "effect"):
            self.assertEqual(self.notes(track(), track(at=5, role=role)), [f"track 2: {note}"])
        for changes in ({"role": "music"}, {"fade_out_s": 0.3}, {"at": 4.5}, {"start_s": 0.5}):
            with self.subTest(changes):
                self.assertEqual(self.notes(track(**{"at": 5} | changes)), [])

    def test_length_is_not_checked_without_ffprobe(self) -> None:
        self.which.return_value = None
        self.assertEqual(self.problems(track(start_s=9)), [])
        note = "ffprobe not found in PATH, so the length of the files in tracks was not checked"
        self.assertEqual(self.notes(track(at=5)), [note])
        self.assertEqual(self.notes(), [])
        self.length.assert_not_called()


if __name__ == "__main__":
    unittest.main()
