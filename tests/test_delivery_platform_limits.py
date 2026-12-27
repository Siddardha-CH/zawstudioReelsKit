import unittest
from datetime import date, timedelta

from reelskit.delivery.platform_limits import film_conflicts, origin, outdated
from reelskit.delivery.profiles import PLATFORMS, RATIOS
from reelskit.standards import MAX_DURATION_S, MIN_DURATION_S, PLATFORM_MAX_AGE_DAYS

API = "for uploads through its API"


class FilmTests(unittest.TestCase):
    def test_length_and_shape_are_compared_with_the_platform(self) -> None:
        for name, ratio, length, expected in (
            ("facebook", "9:16", 90, []),
            ("facebook", "9:16", 90.5, [f"the film is 90.5 s long, the limit for facebook is 90 s {API}"]),
            ("pinterest", "4:5", 4, []),
            ("pinterest", "4:5", 3, ["the film is 3 s long, pinterest needs at least 4 s"]),
            ("pinterest", "16:9", 30, ["the film is 16:9, pinterest asks for 9:16, 4:5 or 1:1"]),
            ("facebook", "1:1", None, [f"the film is 1:1, facebook asks for 9:16 {API}"]),
            ("snapchat", "9:16", 4, [f"the film is 4 s long, snapchat needs at least 5 s {API}"]),
            ("linkedin", "9:16", 700, ["the film is 700 s long, the limit for linkedin is 600 s for videos of a Page"]),
            ("x", "16:9", 180, []),
        ):
            with self.subTest(name, ratio=ratio, length=length):
                self.assertEqual(film_conflicts(PLATFORMS[name], RATIOS[ratio], length), expected)

    def test_shared_profile_takes_every_film_of_the_kit(self) -> None:
        for ratio in RATIOS.values():
            for length in (MIN_DURATION_S, MAX_DURATION_S):
                self.assertEqual(film_conflicts(PLATFORMS["all"], ratio, length), [])


class OriginTests(unittest.TestCase):
    def test_shared_profile_names_its_platforms(self) -> None:
        message = (
            "the platform all stands for instagram, tiktok and youtube, choose another platform for its own limits"
        )
        self.assertEqual(origin(PLATFORMS["all"]), [message])

    def test_missing_zones_are_named(self) -> None:
        names = [
            name for name, platform in PLATFORMS.items() if any("publishes no" in note for note in origin(platform))
        ]
        self.assertEqual(names, ["linkedin", "x", "threads"])
        for name in names:
            self.assertEqual(PLATFORMS[name].zones, PLATFORMS["all"].zones)

    def test_platform_with_its_own_zones_needs_no_note(self) -> None:
        self.assertEqual(origin(PLATFORMS["tiktok"]) + origin(PLATFORMS["facebook"]), [])


class AgeTests(unittest.TestCase):
    def test_limits_are_old_after_six_months(self) -> None:
        platform = PLATFORMS["facebook"]
        last = platform.checked + timedelta(days=PLATFORM_MAX_AGE_DAYS)
        self.assertEqual(outdated(platform, platform.checked) + outdated(platform, last), [])
        found = outdated(platform, last + timedelta(days=1))
        self.assertEqual(len(found), 1)
        self.assertIn(f"facebook were read on {platform.checked}, more than six months ago", found[0])

    def test_limit_is_the_longest_half_of_a_year(self) -> None:
        self.assertEqual(date(2026, 12, 25) - date(2026, 6, 25), timedelta(days=PLATFORM_MAX_AGE_DAYS))


if __name__ == "__main__":
    unittest.main()
