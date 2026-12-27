import json
import tempfile
import unittest
from pathlib import Path

from reelskit.project.lottie_files import is_lottie
from support import touch

LOTTIE = {"v": "5.7.0", "fr": 30, "ip": 0, "op": 60, "w": 100, "h": 100, "layers": []}


class LottieFilesTests(unittest.TestCase):
    def test_only_json_with_the_fields_of_an_animation_counts(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        text = json.dumps(LOTTIE)
        for name, content, expected in (
            ("icon.json", text, True),
            ("ICON.JSON", f"\ufeff{text}", True),
            ("data.json", json.dumps({"layers": [], "fr": 30}), False),
            ("list.json", json.dumps(list(LOTTIE)), False),
            ("cut.json", text[:-5], False),
            ("icon.txt", text, False),
        ):
            with self.subTest(name):
                self.assertIs(is_lottie(touch(root / name, content.encode())), expected)
        self.assertFalse(is_lottie(touch(root / "photo.json", b"\xff\xd8\xff")))
        self.assertFalse(is_lottie(root / "gone.json"))


if __name__ == "__main__":
    unittest.main()
