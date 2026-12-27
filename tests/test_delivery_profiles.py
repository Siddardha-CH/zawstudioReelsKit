import unittest
from dataclasses import astuple
from math import inf

from reelskit.delivery.profiles import PLATFORMS, RATIOS, SIZES, VERTICAL, Zones, ratio_of, strictest
from reelskit.standards import FRAME_RATES, LAYOUT_SIZE, SAFE_MARGIN
from support import ROOT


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
                free, covered = platform.zones_for(VERTICAL), platform.zones
                self.assertEqual((free.top, free.bottom), (covered.top, covered.bottom))
                self.assertEqual(free.left, SAFE_MARGIN)
                self.assertEqual(free.right, max(SAFE_MARGIN, covered.right))

    def test_interface_reaches_less_of_a_lower_film(self) -> None:
        for name, zones in {"4:5": (130, 387), "1:1": (130, 252), "16:9": (130, 130)}.items():
            with self.subTest(name):
                found = PLATFORMS["all"].zones_for(RATIOS[name])
                self.assertEqual((found.top, found.bottom), zones)

    def test_buttons_at_the_side_grow_with_a_wider_film(self) -> None:
        for name, right in {"9:16": 195, "4:5": 195, "1:1": 195, "16:9": 347}.items():
            with self.subTest(name):
                self.assertEqual(PLATFORMS["pinterest"].zones_for(RATIOS[name]).right, right)

    def test_margin_stays_free_on_every_platform(self) -> None:
        for name, platform in PLATFORMS.items():
            for ratio in RATIOS.values():
                with self.subTest(name, ratio=ratio.name):
                    self.assertGreaterEqual(min(astuple(platform.zones_for(ratio))), SAFE_MARGIN)

    def test_zones_of_several_platforms_hold_each_of_them(self) -> None:
        self.assertEqual(strictest([Zones(10, 20, 3, 4), Zones(5, 30, 1, 9)]), Zones(10, 30, 3, 9))
        one = PLATFORMS["snapchat"].zones_for(VERTICAL)
        self.assertEqual(strictest([one]), one)


class PlatformTests(unittest.TestCase):
    def test_shared_profile_is_as_strict_as_the_platforms_that_it_covers(self) -> None:
        shared = PLATFORMS["all"]
        self.assertEqual(shared.covers, ("instagram", "tiktok", "youtube"))
        for name in shared.covers:
            platform = PLATFORMS[name]
            for ratio in RATIOS.values():
                zones = zip(astuple(shared.zones_for(ratio)), astuple(platform.zones_for(ratio)), strict=True)
                self.assertTrue(all(ours >= theirs for ours, theirs in zones), (name, ratio.name))
            for field in ("max_width", "max_mbps", "max_megabytes", "max_s", "max_fps"):
                self.assertLessEqual(getattr(shared, field), getattr(platform, field) or inf, (name, field))
            for field in ("min_s", "min_fps"):
                self.assertGreaterEqual(getattr(shared, field), getattr(platform, field) or 0, (name, field))

    def test_every_platform_takes_the_files_of_the_kit(self) -> None:
        for name, platform in PLATFORMS.items():
            with self.subTest(name):
                self.assertIn("mp4", platform.formats)
                self.assertGreaterEqual(min(FRAME_RATES), platform.min_fps or 0)
                self.assertLessEqual(max(FRAME_RATES), platform.max_fps or inf)
                self.assertEqual(platform.conflicts(SIZES["1080p"]), [])
                self.assertLessEqual(set(platform.ratios), set(RATIOS))
                self.assertIn(platform.best_size, (None, *SIZES))

    def test_every_number_has_a_source_and_a_day_in_the_documentation(self) -> None:
        settings = (ROOT / "docs/architecture/13-render-settings.md").read_text(encoding="utf-8")
        pages = settings + (ROOT / "docs/research.md").read_text(encoding="utf-8")
        for name, platform in PLATFORMS.items():
            with self.subTest(name):
                self.assertEqual(bool(platform.sources), not platform.covers)
                self.assertEqual([source for source in platform.sources if f"]({source})" not in pages], [])
                row = next(line for line in settings.splitlines() if line.startswith(f"| `{name}` |"))
                self.assertIn("strictest" if platform.covers else f"| {platform.checked} |", row)

    def test_messages_name_a_platform_only_for_its_own_zones(self) -> None:
        for name, start in (("all", "the apps leave"), ("threads", "the apps leave"), ("tiktok", "tiktok leaves")):
            with self.subTest(name):
                self.assertEqual(PLATFORMS[name].does("leave"), start)


if __name__ == "__main__":
    unittest.main()
