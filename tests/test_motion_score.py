import importlib.util
import tempfile
import unittest
from pathlib import Path

from reelskit.motion.render import _compose_score
from reelskit.motion.score import run_score
from reelskit.motion.spec import MotionSpec
from support import touch

HAS_NUMPY = importlib.util.find_spec("numpy") is not None


class ScoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "score.py"

    def test_sound_of_the_score_is_returned(self) -> None:
        touch(self.file, b"def compose():\n    return [1, 2]\n")
        self.assertEqual(run_score(self.file, "film/score.py"), [1, 2])

    def test_every_mistake_in_the_score_is_explained(self) -> None:
        for code, message in (
            ("volume = 1", "film/score.py has no compose() function"),
            ("compose = 1", "film/score.py has no compose() function"),
            ("def compose():\n    track = 1", "compose() in film/score.py returns nothing, end it with return"),
            ("def compose(:\n    pass", "film/score.py: SyntaxError: "),
            ("import nothing_like_this", "film/score.py, line 1: ModuleNotFoundError: No module named"),
            ("def compose():\n\n    return synht.kick()", "film/score.py, line 3: NameError: name 'synht'"),
            ("import json\ndef compose():\n    return json.loads('')", "film/score.py, line 3: JSONDecodeError: "),
        ):
            touch(self.file, code.encode())
            with self.subTest(code), self.assertRaises(ValueError) as caught:
                run_score(self.file, "film/score.py")
            self.assertTrue(str(caught.exception).startswith(message), caught.exception)

    def test_syntax_error_names_its_line(self) -> None:
        touch(self.file, b"volume = 1\ndef compose(:\n    pass\n")
        with self.assertRaisesRegex(ValueError, r"\(score\.py, line 2\)"):
            run_score(self.file, "film/score.py")

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_result_that_is_not_a_sound_is_explained(self) -> None:
        spec = MotionSpec("film.html", 3, score="score.py")
        for code in ("{'left': [0]}", "(x for x in [0.1])", "{0.1}", "object()", "[{}]", "['a']", "[]"):
            touch(self.file, f"def compose():\n    return {code}\n".encode())
            with (
                self.subTest(code),
                self.assertRaisesRegex(ValueError, r"^compose\(\) in score\.py returns no usable sound: ."),
            ):
                _compose_score(spec, self.file.parent, self.file.with_name("score.wav"))


if __name__ == "__main__":
    unittest.main()
