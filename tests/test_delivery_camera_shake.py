import unittest
from array import array
from collections.abc import Collection, Iterable
from itertools import repeat
from math import pi, sin

from reelskit.delivery.camera_shake import LENGTH, PARTS, PICTURE, PICTURES_PER_S, SIDE, camera_shake

ALL = range(PARTS)
SECONDS = [index / PICTURES_PER_S for index in range(4 * PICTURES_PER_S)]


def light(place: float) -> float:
    """Return a pattern with detail in every part of a picture. It does not repeat within a possible move."""
    return 30_000 + 9_000 * sin(place / 2.7) + 9_000 * sin(place / 4.1)


def film(way: Iterable[float], moving: Collection[int] = ALL, brightness: Iterable[float] = repeat(1)) -> bytes:
    """Return the lines of pictures that move to the right and down by a part of the picture in percent.

    ``moving`` names the columns of the picture that move.
    """
    values = array("H")
    for move, share in zip(way, brightness, strict=False):
        moved, pixels = move * SIDE / 100, range(SIDE)
        across = [light(x - moved * (x // LENGTH in moving)) for x in pixels]
        down = [light(y - moved * (column in moving)) for column in ALL for y in pixels]
        values.extend(round(value * share) for value in across * PARTS + down)
    return values.tobytes()


class CameraShakeTests(unittest.TestCase):
    def shake(self, pixels: bytes) -> float:
        shake = camera_shake(pixels)
        assert shake is not None
        return shake

    def test_shake_is_measured_in_percent_of_the_picture(self) -> None:
        self.assertEqual(len(film([0])), PICTURE * 2)
        for size in (0.5, 1, 2):
            shake = self.shake(film(size * sin(2 * pi * 4 * second) for second in SECONDS))
            self.assertAlmostEqual(shake, size, delta=size * 0.15)

    def test_still_camera_and_calm_pan_do_not_shake(self) -> None:
        self.assertEqual(self.shake(film(0 for _ in SECONDS)), 0)
        self.assertLess(self.shake(film(20 * second for second in SECONDS)), 0.1)
        self.assertEqual(self.shake(film([0])), 0)

    def test_light_that_changes_is_no_movement(self) -> None:
        self.assertLess(self.shake(film(repeat(0), brightness=[1 - second / 5 for second in SECONDS])), 0.1)

    def test_subject_that_leaves_a_part_of_the_picture_still_is_no_shake(self) -> None:
        way = [3 * sin(2 * pi * 4 * second) for second in SECONDS]
        self.assertEqual(self.shake(film(way, moving=(0, 1, 2))), 0)
        self.assertGreater(self.shake(film(way)), 2)

    def test_picture_without_detail_gives_no_number(self) -> None:
        self.assertIsNone(camera_shake(array("H", [40_000] * PICTURE * 10).tobytes()))


if __name__ == "__main__":
    unittest.main()
