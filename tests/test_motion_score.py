import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.motion.render import compose_score
from reelskit.motion.score import load_score
from reelskit.motion.spec import MotionSpec
from reelskit.sound.cues import Cue, CueWarning
from support import touch

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
HAS_SCIPY = HAS_NUMPY and importlib.util.find_spec("scipy") is not None


class ScoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "score.py"

    def sound(self, *cues: Cue) -> Any:
        return load_score(self.file, "film/score.py").sound(cues)

    def test_sound_of_the_score_is_returned(self) -> None:
        touch(self.file, b"def compose():\n    return [1, 2]\n")
        self.assertEqual(self.sound(Cue(1, "bell")), [1, 2])

    def test_only_a_score_with_a_place_for_the_cues_gets_them(self) -> None:
        for code, expected in (
            ("def compose(cues): return cues", (Cue(1, "bell"),)),
            ("def compose(length=3, cues=()): return length, cues", (3, (Cue(1, "bell"),))),
            ("def compose(length=3): return length", 3),
        ):
            touch(self.file, code.encode())
            with self.subTest(code):
                self.assertEqual(self.sound(Cue(1, "bell")), expected)
        self.assertFalse(load_score(self.file, "film/score.py").takes_cues)

    def test_every_mistake_in_the_score_is_explained(self) -> None:
        for code, message in (
            ("volume = 1", "film/score.py has no compose() function"),
            ("compose = 1", "film/score.py has no compose() function"),
            ("def compose():\n    track = 1", "compose() in film/score.py returns nothing, end it with return"),
            ("def compose(:\n    pass", "film/score.py: SyntaxError: "),
            ("import nothing_like_this", "film/score.py, line 1: ModuleNotFoundError: No module named"),
            ("def compose():\n\n    return synht.kick()", "film/score.py, line 3: NameError: name 'synht'"),
            ("import sys\ndef compose():\n    sys.exit()", "film/score.py, line 3: SystemExit: a score cannot end"),
            ("raise SystemExit(0)", "film/score.py, line 1: SystemExit: a score cannot end the render, remove exit()"),
            ("import json\ndef compose():\n    return json.loads('')", "film/score.py, line 3: JSONDecodeError: "),
        ):
            touch(self.file, code.encode())
            with self.subTest(code), self.assertRaises(ValueError) as caught:
                self.sound()
            self.assertTrue(str(caught.exception).startswith(message), caught.exception)

    def test_syntax_error_names_its_line(self) -> None:
        touch(self.file, b"volume = 1\ndef compose(:\n    pass\n")
        with self.assertRaisesRegex(ValueError, r"\(score\.py, line 2\)"):
            self.sound()

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_result_that_is_not_a_sound_is_explained(self) -> None:
        spec = MotionSpec("film.html", 3, score="score.py")
        for code in ("{'left': [0]}", "(x for x in [0.1])", "{0.1}", "object()", "[{}]", "['a']", "[]"):
            touch(self.file, f"def compose():\n    return {code}\n".encode())
            with (
                self.subTest(code),
                self.assertRaisesRegex(ValueError, r"^compose\(\) in score\.py returns no usable sound: ."),
            ):
                compose_score(spec, self.file.parent, self.file.with_name("score.wav"))

    @unittest.skipUnless(HAS_SCIPY, "numpy and scipy are not installed")
    def test_film_without_a_score_and_without_a_known_cue_is_silent(self) -> None:
        spec, target = MotionSpec("film.html", 3), self.file.with_name("score.wav")
        self.assertIsNone(compose_score(spec, self.file.parent, target))
        with self.assertWarnsRegex(CueWarning, "did you mean 'whoosh'"):
            self.assertIsNone(compose_score(spec, self.file.parent, target, (Cue(1, "woosh"),)))
        self.assertEqual(list(self.file.parent.iterdir()), [])

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_cues_that_nobody_hears_give_a_warning(self) -> None:
        spec, target = MotionSpec("film.html", 3, score="score.py"), self.file.with_name("score.wav")
        cues = (Cue(1, "bell"), Cue(3, "boom"))
        touch(self.file, b"def compose(): return [0.1, 0.2]")
        with self.assertWarnsRegex(CueWarning, r"write compose\(cues\) in score\.py to get them$"):
            compose_score(spec, self.file.parent, target, cues)
        touch(self.file, b"def compose(cues): return [cue.at / 10 for cue in cues]")
        with self.assertWarnsRegex(CueWarning, r"^the cue 'boom' at 3 s comes after the end of the film \(3 s\)$"):
            self.assertEqual(compose_score(spec, self.file.parent, target, cues), target)


if __name__ == "__main__":
    unittest.main()
