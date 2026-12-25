import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.project.timeline import Beats, Timeline
from reelskit.sound.levels import Hit, Levels
from support import FONT, scene, tiny_font, touch

FILM = {
    "duration_s": 4,
    "size": [1080, 1920],
    "background": "#0B0B0F",
    "font": FONT,
    "scenes": [scene(), scene(start=2, end=4)],
}


def timeline(**changes: Any) -> Timeline:
    peaks = (-6.0,) * 100 + (-90.0,) * 60 + (-6.0,) * 240
    fields: dict[str, Any] = {
        "name": "reel",
        "duration": 4,
        "levels": Levels(peaks, peaks),
        "hits": (Hit(2.2, 0.5),),
        "sound_source": "read from the finished film reel.mp4",
        "changes": (2,),
        "change_source": "written in film.json",
        "texts": {},
        "beats": Beats(),
    }
    return Timeline(**fields | changes)


class WaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        touch(Path(FONT), tiny_font("A"))
        touch(Path("reel/data/film.json"), json.dumps(FILM).encode())

    def wave(self, *options: str, **changes: Any) -> tuple[int, Path]:
        """Run the command on a ready timeline and return its exit code and the file of the picture."""
        with (
            mock.patch("reelskit.cli.wave.read_timeline", return_value=timeline(**changes)),
            mock.patch("reelskit.cli.wave.save_picture") as save,
        ):
            code = main(["wave", "reel", *options])
        return code, save.call_args.args[2]

    def test_marks_are_printed_in_the_order_of_the_film_and_are_no_error(self) -> None:
        code, out = self.wave()
        self.assertEqual((code, out), (0, Path("reel/out/wave.png")))
        self.assertEqual(
            self.errors.getvalue().splitlines(),
            [
                "[WARN] 1. 0:01.000 to 0:01.600: silence for 0.60 s",
                "[WARN] 2. 0:02.000 to 0:02.200: hit 0.20 s (6 frames) after the scene change",
            ],
        )
        self.assertEqual(
            self.output.getvalue().splitlines(),
            [
                "Sound: read from the finished film reel.mp4",
                "Scene changes: 1, written in film.json",
                f"[OK] saved the picture of the sound, places to check: 2: {out}",
            ],
        )

    def test_unknown_scene_changes_ask_for_a_render(self) -> None:
        code, _ = self.wave(changes=None, change_source="unknown, because reel.mp4 is missing")
        self.assertEqual(code, 0)
        warning = "[WARN] scene changes are unknown, because reel.mp4 is missing: render the film with `reels render`"
        self.assertIn(warning, self.errors.getvalue())
        self.assertNotIn("after the scene change", self.errors.getvalue())

    def test_frames_of_a_moved_hit_follow_the_film(self) -> None:
        touch(Path("reel/data/film.json"), json.dumps(FILM | {"fps": 60}).encode())
        self.wave()
        self.assertIn("hit 0.20 s (12 frames) after", self.errors.getvalue())

    def test_picture_can_have_another_name(self) -> None:
        self.assertEqual(self.wave("--out", "a.PNG"), (0, Path("a.PNG")))

    def test_wrong_arguments_are_explained(self) -> None:
        Path("folder.png").mkdir()
        for arguments, message in (
            (["missing"], "no motion.json or film.json in "),
            (["reel", "--out", "wave.jpg"], "--out must end with .png, not 'wave.jpg'"),
            (["reel", "--out", "folder.png"], "cannot save to folder.png, it is a folder"),
        ):
            with self.subTest(arguments):
                self.assertEqual(main(["wave", *arguments]), 2)
                self.assertIn(f"[FAIL] {message}", self.errors.getvalue())

    def test_film_that_cannot_be_rendered_is_refused(self) -> None:
        Path(FONT).unlink()
        self.assertEqual(main(["wave", "reel"]), 2)
        self.assertRegex(self.errors.getvalue(), r"^\[FAIL\] .*Main\.ttf")

    def test_missing_ffmpeg_is_explained_before_any_work(self) -> None:
        with mock.patch("reelskit.delivery.runner.shutil.which", return_value=None):
            self.assertEqual(main(["wave", "reel"]), 2)
        self.assertIn("[FAIL] ffmpeg was not found in PATH", self.errors.getvalue())
        self.assertFalse(Path("reel/out").exists())


if __name__ == "__main__":
    unittest.main()
