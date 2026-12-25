from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.footage import Clip
from reelskit.delivery.timing import Span
from support import touch

HAS_NUMPY = importlib.util.find_spec("numpy") is not None


class FlashingCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))


class FlashingArgumentTests(FlashingCase):
    def test_project_without_a_render_is_named(self) -> None:
        Path("reel").mkdir()
        self.assertEqual(main(["flashing", "reel"]), 2)
        self.assertIn(str(Path("reel/out/reel.mp4")), self.errors.getvalue())
        self.assertIn("render the project first", self.errors.getvalue())

    def test_missing_package_names_the_command_that_installs_it(self) -> None:
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual(main(["flashing", "film.mp4"]), 2)
        self.assertRegex(self.errors.getvalue(), r"missing packages: numpy\. Run: python -m pip install .*\[motion\]")

    def test_yes_without_soften_is_refused(self) -> None:
        self.assertEqual(main(["flashing", "film.mp4", "--yes"]), 2)
        self.assertIn("--yes works only with --soften", self.errors.getvalue())


@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class FlashingAnswerTests(FlashingCase):
    """The measurement is replaced here, so that the question and the exit code can be tested without ffmpeg."""

    def setUp(self) -> None:
        super().setUp()
        from reelskit.delivery import flashing

        self.film = touch(Path("reel/out/reel.mp4"))
        self.copy = self.film.with_name("reel.mp4.softened.mp4")
        clip = Clip("reel.mp4", 720, 1280, 4, 30, None)
        self.passing = flashing.Check(self.film, clip, ())
        parts = (
            flashing.Flashing(Span(60, 120, 60), 10, False, (60,)),
            flashing.Flashing(Span(180, 240, 60), 3.5, True, (180,), loops=True),
        )
        self.failing = flashing.Check(self.film, clip, parts)
        self.measure = self.enterContext(mock.patch.object(flashing, "measure", return_value=self.failing))
        saved = [Path("reel/out/reel.mp4-flashing/flash-001.000s.jpg")]
        self.enterContext(mock.patch.object(flashing, "save_frames", return_value=saved))
        self.soften = self.enterContext(mock.patch.object(flashing, "soften", return_value=self.copy))

    def test_passing_film_gives_zero_and_says_what_the_check_is_not(self) -> None:
        old = touch(Path("reel/out/reel.mp4-flashing/flash-001.000s.jpg"))
        self.measure.return_value = self.passing
        self.assertEqual(main(["flashing", "reel", "--soften"]), 0)
        self.measure.assert_called_once_with(self.film)
        self.soften.assert_not_called()
        self.assertFalse(old.parent.exists())
        self.assertIn("[OK] reel.mp4 passes", self.output.getvalue())
        self.assertIn("not a medical test and not a certified analysis", self.output.getvalue())

    def test_failing_film_gives_one_and_names_every_moment(self) -> None:
        self.assertEqual(main(["flashing", "reel"]), 1)
        first, second = self.errors.getvalue().splitlines()
        self.assertEqual(first, "[FAIL] reel.mp4 from 1.00 to 2.00 s: 10 flashes in one second, the limit is 3")
        self.assertIn("from 3.00 to 4.00 s and on when the film starts again: 3.5 flashes between red", second)
        self.assertIn(f"(1): {Path('reel/out/reel.mp4-flashing')}", self.output.getvalue())
        self.assertIn("not a medical test and not a certified analysis", self.output.getvalue())
        self.soften.assert_not_called()

    def test_copy_is_written_only_after_a_yes(self) -> None:
        self.measure.side_effect = lambda film: self.passing if film == self.copy else self.failing
        answers = {"": 1, "n": 1, "no": 1, "y": 0, "Yes ": 0}
        for answer, code in answers.items():
            with self.subTest(answer=answer), mock.patch("builtins.input", return_value=answer) as question:
                self.soften.reset_mock()
                self.assertEqual(main(["flashing", "reel", "--soften"]), code)
                self.assertEqual(self.soften.call_count, 1 - code)
                self.assertIn(str(self.copy), question.call_args.args[0])

    def test_no_keyboard_means_no(self) -> None:
        with mock.patch("builtins.input", side_effect=EOFError):
            self.assertEqual(main(["flashing", "reel", "--soften"]), 2)
        self.soften.assert_not_called()
        self.assertIn("nothing was written, because nobody answered the question", self.errors.getvalue())

    def test_question_names_an_older_copy(self) -> None:
        touch(self.copy)
        with mock.patch("builtins.input", return_value="n") as question:
            main(["flashing", "reel", "--soften"])
        self.assertIn("It replaces the older reel.mp4.softened.mp4", question.call_args.args[0])

    def test_copy_that_still_flashes_gives_one(self) -> None:
        with mock.patch("builtins.input", side_effect=AssertionError("--yes must not ask")):
            self.assertEqual(main(["flashing", "reel", "--soften", "--yes"]), 1)
        self.soften.assert_called_once()
        self.assertIn("still flashes too much", self.output.getvalue())


if __name__ == "__main__":
    unittest.main()
