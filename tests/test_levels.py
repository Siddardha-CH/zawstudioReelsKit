import math
import unittest

from reelskit import standards
from reelskit.sound.levels import Levels, find_hits, loud_places, parse_levels, silences
from reelskit.sound.loudness import TRUE_PEAK_DB

SILENT = -math.inf


def levels(*parts: tuple[float, float]) -> Levels:
    """Build levels from pairs of a length in seconds and a level in decibels."""
    steps = tuple(level for length, level in parts for _ in range(round(length * 100)))
    return Levels(steps, steps)


def times(*parts: tuple[float, float]) -> list[float]:
    return [hit.time for hit in find_hits(levels(*parts).averages)]


class LimitTests(unittest.TestCase):
    def test_limits_have_the_agreed_values(self) -> None:
        self.assertEqual(TRUE_PEAK_DB, -1.5)
        self.assertEqual(standards.SILENCE_DB, -50)
        self.assertEqual(standards.MIN_SILENCE_S, 0.5)


class ParseTests(unittest.TestCase):
    OUTPUT = """frame:0    pts:0       pts_time:0
lavfi.astats.Overall.Peak_level=-5.03
lavfi.astats.Overall.RMS_level=-9.2
frame:1    pts:1920    pts_time:0.01
lavfi.astats.Overall.Peak_level=-inf
lavfi.astats.Overall.RMS_level=-inf
"""

    def test_values_of_every_step_are_read(self) -> None:
        self.assertEqual(parse_levels(self.OUTPUT, 0.02), Levels((-5.03, SILENT), (-9.2, SILENT)))

    def test_sound_shorter_than_the_film_ends_in_silence_and_a_longer_one_is_cut(self) -> None:
        self.assertEqual(parse_levels(self.OUTPUT, 0.04).peaks, (-5.03, SILENT, SILENT, SILENT))
        self.assertEqual(parse_levels(self.OUTPUT, 0.01).averages, (-9.2,))


class PlaceTests(unittest.TestCase):
    def test_silence_counts_from_half_a_second(self) -> None:
        found = silences(levels((1, -10), (0.5, -51), (1, -10), (0.49, SILENT), (1, -10), (0.7, SILENT)))
        self.assertEqual([(place.start, place.end) for place in found], [(1, 1.5), (3.99, 4.69)])

    def test_quiet_sound_at_the_limit_is_not_silence(self) -> None:
        self.assertEqual(silences(levels((2, -50))), [])

    def test_place_starts_above_the_peak_limit(self) -> None:
        self.assertEqual(loud_places(levels((1, -1.5))), [])
        (place,) = loud_places(levels((1, -6), (0.02, -1.4), (0.03, 0.4), (1, -6)))
        self.assertEqual((place.start, place.end, place.peak), (1, 1.05, 0.4))

    def test_loud_places_close_to_each_other_are_one_place(self) -> None:
        close = levels((0.1, 0), (0.4, -6), (0.1, 0.5), (0.6, -6), (0.1, 0))
        self.assertEqual([(place.start, place.end) for place in loud_places(close)], [(0, 0.6), (1.2, 1.3)])


class HitTests(unittest.TestCase):
    def test_hit_is_found_where_the_sound_jumps(self) -> None:
        self.assertEqual(times((1, -30), (0.2, -10), (1, -30), (0.2, -20)), [1, 2.2])

    def test_hit_in_silence_is_found(self) -> None:
        self.assertEqual(times((1, SILENT), (0.2, -10)), [1])

    def test_rising_decaying_and_steady_sound_has_no_hits(self) -> None:
        fade = [(0.01, -60 + step) for step in range(50)]
        self.assertEqual(times(*fade, (1, -10)), [])
        self.assertEqual(times((1, -10), (1, -30)), [])

    def test_small_jumps_and_quiet_noises_are_no_hits(self) -> None:
        self.assertEqual(times((1, -20), (1, -15)), [])
        self.assertEqual(times((1, SILENT), (1, -36)), [])

    def test_hit_that_starts_at_the_end_of_a_step_is_one_hit(self) -> None:
        self.assertEqual(times((1, -30), (0.01, -20), (0.2, -8)), [1])
        self.assertEqual(times((1, -30), (0.01, -28), (0.2, -8)), [1.01])

    def test_stronger_hit_has_the_higher_strength(self) -> None:
        soft, loud = find_hits(levels((1, -30), (0.2, -20), (1, -30), (0.2, -10)).averages)
        self.assertLess(soft.strength, loud.strength)


if __name__ == "__main__":
    unittest.main()
