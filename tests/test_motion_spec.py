import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.delivery.profiles import RATIOS, VERTICAL
from reelskit.film.validation import validate_film
from reelskit.motion.spec import MotionSpec, load_spec, problems
from reelskit.project.config import warnings
from support import ROOT, film_spec, scene, touch


class MotionSpecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "data/motion.json")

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

    def test_folders_are_a_list_of_texts(self) -> None:
        self.assertEqual(self.load(page="a.html", duration=1).allow_folders, ())
        self.assertEqual(self.load(page="a.html", duration=1, allow_folders=["brand"]).allow_folders, ("brand",))
        for value, message in (("brand", "must be a list"), ([1], "item 1 must be text")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, f"allow_folders {message}$"):
                self.load(page="a.html", duration=1, allow_folders=value)

    def test_samples_stay_inside_the_open_shutter(self) -> None:
        times = MotionSpec("a.html", 1, fps=60, samples=5, shutter=0.5).sample_times(30)
        self.assertEqual(len(times), 5)
        self.assertEqual(times[0], 0.5)
        self.assertLess(times[-1], 0.5 + 0.5 / 60)

    def test_missing_files_and_wrong_frame_rate_are_reported(self) -> None:
        spec = MotionSpec("a.html", 4, score="s.py", fps=29)
        self.assertEqual(len(problems(spec, self.root)), 3)

    def test_file_names_only_the_vertical_layout(self) -> None:
        for size in ({"width": 1920}, {"width": 1920, "height": 1080}, {"height": 1350}):
            with self.subTest(size), self.assertRaisesRegex(ValueError, "1080 x 1920, .+ the shape with --ratio$"):
                self.load(page="a.html", duration=4, **size)

    def test_layout_belongs_to_the_chosen_shape_or_to_the_one_of_the_project(self) -> None:
        self.assertEqual(self.load(page="a.html", duration=4).ratio, VERTICAL)
        touch(self.root / "reel.json", b'{"format": "16:9"}')
        spec = self.load(page="a.html", duration=4)
        self.assertEqual((spec.width, spec.height, spec.ratio.name), (1920, 1080, "16:9"))
        square = load_spec(self.root / "motion.json", RATIOS["1:1"])
        self.assertEqual((square.width, square.height, square.ratio.name), (1080, 1080, "1:1"))

    def test_length_has_the_same_limit_as_a_text_film(self) -> None:
        touch(self.root / "a.html")
        message = "motion.json: duration must be from 3 to 180 seconds"
        for seconds, expected in ((2.9, [message]), (3, []), (180, []), (180.1, [message]), (600, [message])):
            with self.subTest(seconds=seconds):
                self.assertEqual(problems(MotionSpec("a.html", seconds), self.root), expected)
                text_film = validate_film(film_spec(duration_s=seconds, scenes=[scene()]), self.root)
                self.assertEqual(any("from 3 to 180 seconds" in text for text in text_film), bool(expected))

    def test_loudness_outside_the_range_is_reported(self) -> None:
        touch(self.root / "a.html")
        for lufs, expected in ((-70, 0), (-5, 0), (-70.5, 1), (-4.9, 1)):
            with self.subTest(lufs):
                found = problems(MotionSpec("a.html", 3, audio_lufs=lufs), self.root)
                self.assertEqual(found, [f"motion.json: audio_lufs must be from -70 to -5, not {lufs:g}"] * expected)

    def test_allowed_addresses_are_read_and_checked(self) -> None:
        touch(self.root / "a.html")
        self.assertEqual(self.load(page="a.html", duration=3).allow_network, ())
        spec = self.load(page="a.html", duration=3, allow_network=["https://example.com", "https://example.com/a"])
        self.assertEqual(spec.allow_network, ("https://example.com", "https://example.com/a"))
        self.assertEqual(
            problems(spec, self.root),
            [
                "motion.json: allow_network item 2 must be only a scheme and a host, such as https://example.com, "
                "not https://example.com/a"
            ],
        )
        for value, message in (("https://example.com", "must be a list"), ([1], "item 1 must be text")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, f"allow_network {message}"):
                self.load(page="a.html", duration=3, allow_network=value)

    def test_score_that_is_not_a_python_file_is_reported(self) -> None:
        for name in ("a.html", "song.mp3", "score.PY"):
            touch(self.root / name)
        self.assertEqual(problems(MotionSpec("a.html", 3, score="score.PY"), self.root), [])
        self.assertEqual(
            problems(MotionSpec("a.html", 3, score="song.mp3"), self.root),
            ["motion.json: score must be a Python file with a compose() function, not song.mp3"],
        )

    def test_folder_that_the_page_cannot_get_is_reported(self) -> None:
        touch(self.root / "a.html")
        spec = MotionSpec("a.html", 3, allow_folders=("brand",))
        message = "motion.json: allow_folders cannot open brand: there is no such folder where reels runs"
        self.assertEqual(problems(spec, self.root), [message])

    def test_template_film_is_complete(self) -> None:
        spec = load_spec(ROOT / "templates" / "project" / "data" / "motion.json")
        self.assertEqual(problems(spec, ROOT), [])
        self.assertEqual(warnings(ROOT / "templates" / "project"), [])


if __name__ == "__main__":
    unittest.main()
