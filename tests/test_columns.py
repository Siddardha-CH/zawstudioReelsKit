import unittest

from reelskit.cli.columns import printable, shorten, width

SUMMER = "\u590f\u306e\u6620\u50cf"


class ColumnTests(unittest.TestCase):
    def test_width_counts_the_columns_of_a_terminal(self) -> None:
        samples = {
            "": 0,
            "film": 4,
            "\u017c\u00f3\u0142ty": 5,
            "z\u0307o\u0301\u0142ty": 5,
            SUMMER: 8,
            "a\u200bb": 2,
            "\U0001f3ac": 2,
        }
        for text, columns in samples.items():
            with self.subTest(text=ascii(text)):
                self.assertEqual(width(text), columns)

    def test_printable_text_stays_in_its_line(self) -> None:
        samples = {
            "\u017c\u00f3\u0142ty film": "\u017c\u00f3\u0142ty film",
            "z\u0307": "\u017c",
            "red\x1b[31m": "red?[31m",
            "two\nlines\u2028more": "two?lines?more",
            "left\u202eright": "leftright",
            "half\ud83c": "half?",
        }
        for text, shown in samples.items():
            with self.subTest(text=ascii(text)):
                self.assertEqual(printable(text), shown)

    def test_a_short_text_is_not_cut(self) -> None:
        self.assertEqual(shorten("summer", 6), "summer")
        self.assertEqual(shorten(SUMMER, 8), SUMMER)

    def test_a_long_text_keeps_its_start_and_its_end(self) -> None:
        self.assertEqual(shorten("summer-in-gdansk-v2", 12), "summe...k-v2")

    def test_a_cut_text_never_takes_more_than_the_limit(self) -> None:
        for text in ("summer-in-gdansk-version-2", SUMMER * 9, f"a{SUMMER * 9}", "z\u0307" * 40):
            for limit in range(12, 26):
                with self.subTest(text=ascii(text), limit=limit):
                    self.assertLessEqual(width(shorten(text, limit)), limit)
                    self.assertGreaterEqual(width(shorten(text, limit)), min(limit - 2, width(text)))


if __name__ == "__main__":
    unittest.main()
