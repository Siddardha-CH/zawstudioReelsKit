import unittest

from reelskit.sound.words import SpokenWord, in_order


class OrderTests(unittest.TestCase):
    def test_exact_times_stay_as_they_are(self) -> None:
        words = [SpokenWord("Hello", 0.5, 0.9), SpokenWord("there.", 0.9, 1.4), SpokenWord("Bye", 3, 3.2)]
        self.assertEqual(in_order(words), words)
        self.assertEqual(in_order([]), [])

    def test_every_word_gets_a_time_of_its_own(self) -> None:
        for times, expected in (
            (((5.4, 5.4), (5.4, 5.4), (5.4, 5.6)), ((5.4, 5.41), (5.41, 5.42), (5.42, 5.6))),
            (((1, 2), (1.5, 3)), ((1, 1.5), (1.5, 3))),
            (((2, 2.5), (1, 1.2)), ((2, 2.01), (2.01, 2.02))),
            (((-0.2, 0.3), (0.3, 0.1)), ((0, 0.3), (0.3, 0.31))),
            (((0.12345, 0.98765),), ((0.123, 0.988),)),
        ):
            with self.subTest(times=times):
                found = in_order([SpokenWord("a", *time) for time in times])
                self.assertEqual([(word.start, word.end) for word in found], list(expected))

    def test_pieces_without_a_text_are_left_out(self) -> None:
        self.assertEqual(in_order([SpokenWord("", 0, 1), SpokenWord("a", 1, 2)]), [SpokenWord("a", 1, 2)])


if __name__ == "__main__":
    unittest.main()
