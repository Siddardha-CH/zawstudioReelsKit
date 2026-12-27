import unittest

from reelskit.cli.codes import identify
from reelskit.cli.platform_label import concerns, labelled, without_label

LONG = "the film is 120 s long, the limit for facebook is 90 s"


class LabelTests(unittest.TestCase):
    def test_only_a_message_of_some_platforms_gets_their_names(self) -> None:
        found = {"instagram": ["A", "B", "B"], "tiktok": ["B", "A", "C"], "x": ["A", "C"]}
        self.assertEqual(labelled(found), ["A", "for instagram and tiktok: B", "for tiktok and x: C"])
        self.assertEqual(labelled({"x": ["A"]}), ["A"])

    def test_label_does_not_change_the_code_of_the_message(self) -> None:
        for label in ("for facebook: ", "for facebook and x: ", "for facebook, x and tiktok: "):
            with self.subTest(label):
                self.assertEqual(identify(label + LONG), identify(LONG))

    def test_text_that_only_looks_like_a_label_stays(self) -> None:
        for text in ("for example: x", "for x", "look for x: y", "for x or tiktok: y"):
            with self.subTest(text):
                self.assertEqual(without_label(text), text)
                self.assertTrue(concerns(text, "tiktok"))

    def test_message_concerns_the_named_platforms(self) -> None:
        for platform, expected in (("facebook", True), ("x", True), ("tiktok", False)):
            with self.subTest(platform):
                self.assertEqual(concerns(f"for facebook and x: {LONG}", platform), expected)


if __name__ == "__main__":
    unittest.main()
