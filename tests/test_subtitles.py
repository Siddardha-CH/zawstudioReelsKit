import unittest

from reelskit.project.captions import Caption, parse_srt
from reelskit.project.subtitles import subrip


class SubripTests(unittest.TestCase):
    def test_file_has_numbers_times_and_texts(self) -> None:
        captions = [Caption(0, 1.5, "Zażółć gęślą jaźń"), Caption(3661.0016, 3662.25, "Two\nlines")]
        self.assertEqual(
            subrip(captions),
            "1\n00:00:00,000 --> 00:00:01,500\nZażółć gęślą jaźń\n\n2\n01:01:01,002 --> 01:01:02,250\nTwo\nlines\n",
        )

    def test_caption_cannot_end_the_file_early_or_have_no_length(self) -> None:
        text = subrip([Caption(1, 1.0001, "First\n\n  second "), Caption(2, 3, "Third")])
        self.assertIn("00:00:01,000 --> 00:00:01,001\nFirst\nsecond\n\n2\n", text)

    def test_import_reads_the_same_captions_again(self) -> None:
        captions = [Caption(0.25, 1.5, "One"), Caption(1.5, 2.75, "Two\nlines")]
        self.assertEqual(parse_srt(subrip(captions)), (captions, []))


if __name__ == "__main__":
    unittest.main()
