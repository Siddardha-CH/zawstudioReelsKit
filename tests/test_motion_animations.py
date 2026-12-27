import unittest

from reelskit.motion.animations import Animations, joined


class JoinedTests(unittest.TestCase):
    def test_every_browser_adds_what_it_saw(self) -> None:
        first = Animations(frozenset({"drop"}), frozenset({"color"}))
        second = Animations(frozenset({"drop", "spin"}))
        self.assertEqual(joined([first, second]), Animations(frozenset({"drop", "spin"}), frozenset({"color"})))
        self.assertEqual(joined([]), Animations())


if __name__ == "__main__":
    unittest.main()
