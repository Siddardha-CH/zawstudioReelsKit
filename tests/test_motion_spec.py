import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.motion.spec import MotionSpec, load_spec, problems
from support import ROOT


class MotionSpecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def load(self, **values: Any) -> MotionSpec:
        path = self.root / "motion.json"
        path.write_text(json.dumps(values), encoding="utf-8")
        return load_spec(path)

    def test_frame_count_follows_duration(self) -> None:
        self.assertEqual(self.load(page="a.html", duration=29.5, fps=60).frames, 1770)

    def test_unknown_fields_and_bad_values_are_rejected(self) -> None:
        for values in ({"speed": 2}, {"duration": 0}, {"samples": 0}, {"shutter": 1.5}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.load(**{"page": "a.html", "duration": 1, **values})

    def test_missing_fields_are_named(self) -> None:
        with self.assertRaisesRegex(ValueError, "duration, page"):
            self.load(fps=60)

    def test_wrong_types_are_named(self) -> None:
        cases = {"duration": "a number", "page": "text", "fps": "a whole number", "shutter": "a number"}
        for field, expected in cases.items():
            for value in ("10" if field != "page" else 10, None, [1]):
                message = f"^motion.json: {field} must be {expected}$"
                with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, message):
                    self.load(**{"page": "a.html", "duration": 1, field: value})

    def test_samples_stay_inside_the_open_shutter(self) -> None:
        times = MotionSpec("a.html", 1, fps=60, samples=5, shutter=0.5).sample_times(30)
        self.assertEqual(len(times), 5)
        self.assertEqual(times[0], 0.5)
        self.assertLess(times[-1], 0.5 + 0.5 / 60)

    def test_motion_film_has_the_same_length_limit_as_film_json(self) -> None:
        self.assertEqual(problems(MotionSpec("a.html", 180), ROOT)[1:], [])
        self.assertIn(
            "motion.json: duration must be at most 180 seconds, the same limit as film.json",
            problems(MotionSpec("a.html", 600), ROOT),
        )

    def test_missing_files_and_wrong_format_are_reported(self) -> None:
        spec = MotionSpec("a.html", 1, score="s.py", width=1920, fps=29)
        self.assertEqual(len(problems(spec, self.root)), 4)

    def test_template_film_is_complete(self) -> None:
        spec = load_spec(ROOT / "templates" / "project" / "data" / "motion.json")
        self.assertEqual(problems(spec, ROOT), [])


if __name__ == "__main__":
    unittest.main()
