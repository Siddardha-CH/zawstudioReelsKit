import math
import unittest
from typing import Any

from reelskit.motion.spec import MotionSpec
from reelskit.sound.target import LoudnessTarget, target_problems
from support import film_spec


class LoudnessTargetTests(unittest.TestCase):
    def test_number_is_printed_with_its_place(self) -> None:
        self.assertEqual(str(LoudnessTarget()), "target -14 LUFS (default)")
        self.assertEqual(str(LoudnessTarget(-20.0206, "from reel.json")), "target -20 LUFS (from reel.json)")
        self.assertEqual(str(LoudnessTarget(-16.5, "your choice")), "target -16.5 LUFS (your choice)")

    def test_film_may_miss_the_target_by_its_tolerance(self) -> None:
        for lufs, tolerance, met in ((-17, 1, True), (-14.9, 1, False), (-14.9, 2, True), (-math.inf, 2, False)):
            with self.subTest(lufs=lufs, tolerance=tolerance):
                self.assertEqual(LoudnessTarget(-16, "", tolerance).met_by(lufs), met)

    def test_only_a_number_in_the_range_is_accepted(self) -> None:
        for value in (None, -70, -16, -14.5, -5):
            with self.subTest(value=value):
                self.assertEqual(target_problems("target_lufs", value), [])
        for value in (-70.5, -4.9, 0, 14):
            with self.subTest(value=value):
                problem = f"target_lufs must be from -70 to -5, not {value:g}"
                self.assertEqual(target_problems("target_lufs", value), [problem])
        for wrong in ("-16", True, [-16], math.nan, -math.inf):
            with self.subTest(value=wrong):
                self.assertEqual(target_problems("--target", wrong), ["--target must be a number"])


class TargetFieldsTests(unittest.TestCase):
    def test_both_kinds_of_film_read_the_new_and_the_older_name(self) -> None:
        for name, chosen in ((None, None), ("target_lufs", -16), ("audio_lufs", -18)):
            fields: dict[str, Any] = {name: chosen} if name else {}
            for spec in (film_spec(**fields), MotionSpec("a.html", 3, **fields)):
                with self.subTest(name=name, spec=type(spec).__name__):
                    self.assertEqual((spec.chosen_lufs, spec.lufs), (chosen, chosen or -14))
                    self.assertEqual(spec.loudness_problems(), [])

    def test_two_names_at_once_are_a_problem(self) -> None:
        for spec in (film_spec(target_lufs=-16, audio_lufs=-16), MotionSpec("a", 3, target_lufs=-16, audio_lufs=-14)):
            self.assertRegex(spec.loudness_problems()[0], "two names for the same loudness, keep only target_lufs")


if __name__ == "__main__":
    unittest.main()
