import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.motion.cue_labels import strip_filter
from reelskit.motion.spec import MotionSpec
from reelskit.sound.cues import Cue

SPEC = MotionSpec("film.html", 10)


class StripTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        font = self.folder / "installed.ttf"
        font.write_bytes(b"font")
        self.enterContext(mock.patch("reelskit.motion.cue_labels.choose_font", return_value=font))

    def strip(self, times: list[float], *cues: Cue) -> tuple[str, dict[int, list[str]]]:
        """Return the filters and the lines of text under every picture."""
        for old in self.folder.glob("*.txt"):
            old.unlink()
        filters = strip_filter(cues, times, SPEC, self.folder)
        shown: dict[int, list[str]] = {}
        for file in sorted(self.folder.glob("*.txt")):
            index = int(file.stem.split("-")[0])
            shown.setdefault(index, []).append(file.read_text(encoding="utf-8"))
            self.assertIn(f"textfile={file.name}:", filters)
        return filters, shown

    def test_cue_stands_under_the_nearest_picture(self) -> None:
        filters, shown = self.strip([1, 3, 5], Cue(0.4, "kick"), Cue(1.9, "bell"), Cue(2.1, "zap"), Cue(5.9, "boom"))
        self.assertEqual(shown, {0: ["kick 0.4 s", "bell 1.9 s"], 1: ["zap 2.1 s"], 2: ["boom 5.9 s"]})
        self.assertTrue(filters.startswith("pad=iw:ih+92:0:0:white,drawtext="))
        self.assertEqual(filters.count("enable='eq(n,0)'"), 2)
        self.assertEqual((self.folder / "font").read_bytes(), b"font")

    def test_cue_far_from_every_picture_is_left_out(self) -> None:
        cues = (Cue(1.2, "bell"), Cue(4, "boom"))
        self.assertEqual(self.strip([1, 1.5], *cues)[1], {0: ["bell 1.2 s"]})
        self.assertEqual(self.strip([1], *cues)[1], {0: ["bell 1.2 s"]})
        self.assertEqual(self.strip([1, 1], *cues)[1], {0: ["bell 1.2 s"]})

    def test_many_cues_of_one_picture_are_counted(self) -> None:
        cues = [Cue(at / 10, "hat") for at in range(1, 6)]
        self.assertEqual(self.strip([1, 9], *cues)[1], {0: ["hat 0.1 s", "hat 0.2 s", "and 3 more"]})

    def test_long_name_stays_inside_its_picture(self) -> None:
        ((line,),) = self.strip([1], Cue(1, "very_long_name_of_a_sound_" * 3))[1].values()
        self.assertLess(len(line), 40)
        self.assertTrue(line.endswith("…"), line)

    def test_film_without_cues_that_are_heard_has_no_strip(self) -> None:
        for cues in ((), (Cue(10, "bell"),)):
            with self.subTest(cues=cues):
                self.assertEqual(self.strip([1, 9.9], *cues), ("", {}))


if __name__ == "__main__":
    unittest.main()
