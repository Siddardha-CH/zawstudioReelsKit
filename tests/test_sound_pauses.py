import math
import unittest

from reelskit import standards
from reelskit.sound.levels import Levels
from reelskit.sound.pauses import find, find_limit

SILENT = -math.inf
WORDS = [(0.1, -4.0), (0.1, -10.0), (0.05, -30.0)] * 6


def peaks(*parts: tuple[float, float]) -> tuple[float, ...]:
    """Build the peak of every 10 ms from pairs of a length in seconds and a level in decibels."""
    return tuple(level for length, level in parts for _ in range(round(length * 100)))


def spans(*parts: tuple[float, float], shortest: float = 0.6, margin: float = 0.2) -> tuple[tuple[float, float], ...]:
    levels = peaks(*parts)
    limit = find_limit(levels, shortest)
    assert limit is not None
    return find(Levels(levels, levels), limit, shortest, margin).spans


class LimitTests(unittest.TestCase):
    def test_rules_have_the_agreed_values(self) -> None:
        self.assertEqual((standards.MIN_PAUSE_S, standards.PAUSE_MARGIN_S), (0.6, 0.2))
        levels = (standards.PAUSE_BELOW_VOICE_DB, standards.NOISE_RESERVE_DB, standards.MIN_VOICE_OVER_NOISE_DB)
        self.assertEqual(levels, (35, 6, 12))

    def test_limit_follows_the_voice_in_a_quiet_room(self) -> None:
        self.assertEqual(find_limit(peaks(*WORDS, (1, SILENT), *WORDS), 0.6), -39)
        self.assertEqual(find_limit(peaks(*WORDS, (1, -60), *WORDS), 0.6), -39)
        quieter = [(length, level - 20) for length, level in WORDS]
        self.assertEqual(find_limit(peaks(*quieter, (1, SILENT), *quieter), 0.6), -59)

    def test_limit_lies_above_steady_noise(self) -> None:
        self.assertEqual(find_limit(peaks(*WORDS, (1, -30), *WORDS), 0.6), -24)

    def test_noise_as_loud_as_the_voice_does_not_raise_the_limit(self) -> None:
        self.assertEqual(find_limit(peaks(*WORDS, (1, -20), *WORDS), 0.6), -39)
        self.assertEqual(find_limit(peaks((5, -20)), 0.6), -55)

    def test_long_word_is_no_noise(self) -> None:
        self.assertEqual(find_limit(peaks(*WORDS, (1, -4), (1, SILENT), *WORDS), 0.6), -39)

    def test_silence_alone_has_no_limit(self) -> None:
        self.assertIsNone(find_limit(peaks((3, SILENT)), 0.6))
        self.assertIsNone(find_limit((), 0.6))


class PauseTests(unittest.TestCase):
    def test_margin_stays_next_to_the_words(self) -> None:
        self.assertEqual(spans(*WORDS, (1, -60), *WORDS), ((1.7, 2.3),))
        self.assertEqual(spans(*WORDS, (1, -60), *WORDS, margin=0), ((1.5, 2.5),))

    def test_only_long_pauses_count(self) -> None:
        self.assertEqual(spans(*WORDS, (0.59, -60), *WORDS, (0.6, -60), *WORDS), ((3.79, 3.99),))
        self.assertEqual(spans(*WORDS, (0.59, -60), *WORDS, shortest=0.5), ((1.7, 1.89),))

    def test_start_and_end_of_the_recording_go_completely(self) -> None:
        self.assertEqual(spans((1, -60), *WORDS, (1, SILENT)), ((0, 0.8), (2.7, math.inf)))

    def test_quiet_end_of_a_word_is_kept_by_the_margin(self) -> None:
        ((start, end),) = spans(*WORDS, (0.15, -45), (1, -60), *WORDS)
        self.assertGreaterEqual(start, 1.65)
        self.assertEqual(end, 2.45)

    def test_quietest_place_explains_an_empty_result(self) -> None:
        levels = peaks(*WORDS, (1, -20), *WORDS)
        found = find(Levels(levels, levels), -39, 0.6, 0.2)
        self.assertEqual((found.quietest, found.spans), (-20, ()))
        short = peaks((0.2, SILENT))
        self.assertEqual(find(Levels(short, short), -39, 0.6, 0.2).quietest, -90)


if __name__ == "__main__":
    unittest.main()
