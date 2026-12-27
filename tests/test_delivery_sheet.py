import unittest

from reelskit.delivery.profiles import Zones
from reelskit.delivery.sheet import sheet_filter


class SheetTests(unittest.TestCase):
    def test_every_picture_gets_a_place(self) -> None:
        for count, layout in ((1, "6x1"), (6, "6x1"), (7, "6x2"), (24, "6x4")):
            with self.subTest(count=count):
                self.assertEqual(sheet_filter(count), f"scale=360:-2,tile={layout}:padding=8")

    def test_zones_are_shaded_before_the_pictures_get_smaller(self) -> None:
        sides = ("x=0:w=130:y=240:h=ih-900", "x=iw-195:w=195:y=240:h=ih-900")
        shaded = sheet_filter(3, Zones(240, 660, 130, 195))
        for box in ("x=0:y=0:w=iw:h=240", "x=0:y=ih-660:w=iw:h=660", *sides):
            with self.subTest(box=box):
                self.assertIn(f"drawbox={box}", shaded)
        self.assertTrue(shaded.endswith(f",{sheet_filter(3)}"))

    def test_strip_goes_under_the_small_picture(self) -> None:
        self.assertEqual(sheet_filter(2, strip="pad=iw:ih+20"), "scale=360:-2,pad=iw:ih+20,tile=6x1:padding=8")


if __name__ == "__main__":
    unittest.main()
