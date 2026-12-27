import unittest

from reelskit.delivery.profiles import PLATFORMS, RATIOS, SIZES, VERTICAL, ratio_of
from reelskit.standards import LAYOUT_SIZE, SAFE_MARGIN


class RatioTests(unittest.TestCase):
    def test_every_layout_has_the_shape_of_its_name(self) -> None:
        self.assertEqual(list(RATIOS), ["9:16", "4:5", "1:1", "16:9"])
        self.assertEqual(VERTICAL.layout, LAYOUT_SIZE)
        for name, ratio in RATIOS.items():
            with self.subTest(name):
                across, down = map(int, name.split(":"))
                self.assertEqual(ratio.width * down, ratio.height * across)
                self.assertEqual(min(ratio.layout), min(LAYOUT_SIZE))

    def test_name_of_a_file_has_no_colon(self) -> None:
        self.assertEqual([ratio.file_part for ratio in RATIOS.values()], ["9x16", "4x5", "1x1", "16x9"])

    def test_ratio_is_known_from_any_size(self) -> None:
        for name, ratio in RATIOS.items():
            for size in SIZES.values():
                with self.subTest(name, size=size.name):
                    shaped = size.shaped(ratio)
                    self.assertEqual(ratio_of(shaped.width, shaped.height), ratio)
        self.assertIsNone(ratio_of(1080, 1440))


class SizeTests(unittest.TestCase):
    def test_size_keeps_its_name_and_its_short_side_in_every_shape(self) -> None:
        for name, expected in (
            ("9:16", [(720, 1280), (1080, 1920), (2160, 3840)]),
            ("4:5", [(720, 900), (1080, 1350), (2160, 2700)]),
            ("1:1", [(720, 720), (1080, 1080), (2160, 2160)]),
            ("16:9", [(1280, 720), (1920, 1080), (3840, 2160)]),
        ):
            with self.subTest(name):
                shaped = [size.shaped(RATIOS[name]) for size in SIZES.values()]
                self.assertEqual([(size.width, size.height) for size in shaped], expected)
                self.assertEqual([size.scale for size in shaped], [size.scale for size in SIZES.values()])
                self.assertEqual([size.name for size in shaped], list(SIZES))


class ZonesTests(unittest.TestCase):
    def test_film_that_fills_the_phone_has_the_zones_of_the_platform(self) -> None:
        for name, platform in PLATFORMS.items():
            with self.subTest(name):
                self.assertEqual(platform.zones_for(VERTICAL), platform.zones)

    def test_interface_reaches_less_of_a_lower_film(self) -> None:
        for name, zones in {"4:5": (130, 387), "1:1": (130, 252), "16:9": (130, 130)}.items():
            with self.subTest(name):
                found = PLATFORMS["all"].zones_for(RATIOS[name])
                self.assertEqual((found.top, found.bottom), zones)

    def test_margin_stays_free_on_every_platform(self) -> None:
        for name, platform in PLATFORMS.items():
            for ratio in RATIOS.values():
                with self.subTest(name, ratio=ratio.name):
                    zones = platform.zones_for(ratio)
                    self.assertGreaterEqual(min(zones.top, zones.bottom), SAFE_MARGIN)


if __name__ == "__main__":
    unittest.main()
