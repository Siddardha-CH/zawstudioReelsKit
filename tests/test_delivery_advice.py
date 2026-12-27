import unittest
from typing import Any

from reelskit.delivery.advice import advise
from reelskit.delivery.footage import Clip
from reelskit.delivery.profiles import CONTENT, PLATFORMS, QUALITIES, RATIOS, parse_size


def clip(**changes: Any) -> Clip:
    data: dict[str, Any] = {"name": "a.mp4", "width": 1080, "height": 1920, "duration": 10.0, "fps": 60.0}
    data |= {"motion_fps": changes.get("fps", 60.0)} | changes
    return Clip(**data)


UHD = {"width": 2160, "height": 3840}


class FrameRateTests(unittest.TestCase):
    def fps(self, content: str | None, *clips: Clip) -> int:
        return advise(CONTENT[content] if content else None, PLATFORMS["all"], clips).fps

    def test_content_decides_without_footage(self) -> None:
        for name in ("gaming", "sport", "screen-recording", "fast-graphics"):
            self.assertEqual(self.fps(name), 60, name)
        for name in ("brand", "talking-head", "cinematic", "slideshow"):
            self.assertEqual(self.fps(name), 30, name)
        self.assertEqual(self.fps(None), 30)

    def test_missing_frames_are_never_invented(self) -> None:
        self.assertEqual(self.fps("gaming", clip(fps=30.0)), 30)
        self.assertEqual(self.fps("gaming", clip(motion_fps=30.0)), 30)

    def test_drawn_motion_is_not_limited_by_footage(self) -> None:
        self.assertEqual(self.fps("fast-graphics", clip(fps=30.0)), 60)

    def test_output_divides_evenly_into_the_footage(self) -> None:
        cases = ((23.976, "cinematic", 24), (25.0, "brand", 25), (50.0, "sport", 50), (50.0, "brand", 25))
        for recorded, content, expected in cases:
            with self.subTest(recorded=recorded, content=content):
                self.assertEqual(self.fps(content, clip(fps=recorded)), expected)
        self.assertEqual(self.fps("sport", clip(fps=120.0)), 60)
        self.assertEqual(self.fps("brand", clip(fps=30.0, motion_fps=18.0)), 30)

    def test_longest_footage_wins_when_rates_are_mixed(self) -> None:
        self.assertEqual(self.fps("brand", clip(fps=25.0, duration=30.0), clip(fps=30.0)), 25)

    def test_changing_rate_counts_as_its_usual_rate(self) -> None:
        self.assertEqual(self.fps("brand", clip(fps=24.8, motion_fps=23.5, changing_fps=30.0)), 30)
        self.assertEqual(self.fps("gaming", clip(fps=45.0, motion_fps=41.0, changing_fps=60.0)), 60)

    def test_undeclared_content_follows_the_footage(self) -> None:
        self.assertEqual(self.fps(None, clip()), 60)
        self.assertEqual(self.fps(None, clip(motion_fps=30.0)), 30)


class SizeTests(unittest.TestCase):
    def size(self, platform: str, *clips: Clip) -> str:
        return advise(None, PLATFORMS[platform], clips).size.name

    def test_4k_needs_sharp_footage_and_a_platform_that_uses_it(self) -> None:
        self.assertEqual(self.size("youtube", clip(**UHD)), "4k")
        self.assertEqual(self.size("instagram", clip(**UHD)), "1080p")
        self.assertEqual(self.size("youtube", clip(**UHD), clip()), "1080p")
        self.assertEqual(self.size("youtube", clip(width=3840, height=2160)), "1080p")
        self.assertEqual(self.size("youtube"), "1080p")

    def test_weak_footage_is_named(self) -> None:
        warnings = advise(None, PLATFORMS["all"], [clip(width=1920, height=1080, motion_fps=30.0)]).warnings
        self.assertEqual(len(warnings), 2)
        self.assertIn("about 30 new frames/s", warnings[0])
        self.assertIn("enlarged 1.8 times", warnings[1])

    def test_changing_rate_is_named_with_what_happens(self) -> None:
        self.assertEqual(advise(None, PLATFORMS["all"], [clip()]).warnings, ())
        warnings = advise(None, PLATFORMS["all"], [clip(fps=50.0, motion_fps=20.0, changing_fps=30.07)]).warnings
        text = (
            "a.mp4: its frame rate changes around 30 fps, so the render converts it to the fps of the film and keeps "
            "the sound in place"
        )
        self.assertEqual(warnings, (text,))

    def test_hdr_is_named_with_what_happens(self) -> None:
        warnings = advise(None, PLATFORMS["all"], [clip(is_hdr=True)]).warnings
        self.assertEqual(warnings, ("a.mp4 is HDR, it will be converted to the normal colors of the film",))

    def test_footage_is_cropped_to_the_shape_of_the_film(self) -> None:
        for name, width, height, size in (
            ("16:9", 3840, 2160, "4k"),
            ("16:9", 2160, 3840, "1080p"),
            ("1:1", 3840, 2160, "4k"),
            ("4:5", 3840, 2160, "1080p"),
        ):
            with self.subTest(name, width=width):
                footage = [clip(width=width, height=height)]
                self.assertEqual(advise(None, PLATFORMS["youtube"], footage, RATIOS[name]).size.name, size)
        advice = advise(None, PLATFORMS["all"], [clip()], RATIOS["16:9"])
        self.assertEqual((advice.size.width, advice.size.height), (1920, 1080))
        self.assertEqual(advice.size_reason, "the footage has no detail for 4K after a 16:9 crop")
        self.assertIn("a full-screen 16:9 crop is enlarged 1.8 times", advice.warnings[0])

    def test_sizes_are_read_from_names_and_pairs(self) -> None:
        self.assertIsNone(parse_size("auto"))
        self.assertEqual(parse_size([1080, 1920]), parse_size("1080p"))
        with self.assertRaisesRegex(ValueError, "unknown size"):
            parse_size([1920, 1080])


class QualityTests(unittest.TestCase):
    def test_blur_density_is_the_same_at_every_rate(self) -> None:
        standard, master = QUALITIES["standard"], QUALITIES["master"]
        self.assertEqual((standard.samples(30, 0.5), standard.samples(60, 0.5)), (16, 8))
        self.assertEqual((master.samples(30, 0.5), master.samples(60, 0.5)), (24, 12))

    def test_no_blur_needs_one_sample(self) -> None:
        self.assertEqual(QUALITIES["draft"].samples(30, 0.5), 1)
        self.assertEqual(QUALITIES["standard"].samples(30, 0), 1)


if __name__ == "__main__":
    unittest.main()
