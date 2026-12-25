import unittest
from collections.abc import Callable
from math import hypot
from pathlib import Path

from reelskit.project.picture_match import GRID, MIN_EDGES, Fingerprint, fingerprint, similar
from reelskit.standards import SIMILAR_PICTURE_SHARE

type Shape = Callable[[int, int], bool]
SIDE = range(GRID + 1)
CELLS = [(x, y) for y in SIDE for x in SIDE]


def ring(x: int, y: int) -> bool:
    return 3.5 < hypot(x - 8, y - 8) < 7


def bars(x: int, y: int) -> bool:
    return x % 5 < 2 and 2 < y < 14


def shrunken(shape: Shape, color: int, background: int | None = None, noise: int = 0) -> bytes:
    """Return a drawing as ffmpeg gives it: three colour planes and the transparency, the size of the fingerprint."""
    behind = background or 0
    plane = bytes(color if shape(x, y) else abs(behind - (x * y) % (noise + 1)) for x, y in CELLS)
    alpha = bytes(255 if shape(x, y) or background is not None else 0 for x, y in CELLS)
    return plane * 3 + alpha


def groups(**pictures: bytes) -> list[list[str]]:
    found = similar({Path(name): fingerprint(pixels) for name, pixels in pictures.items()})
    return [sorted(file.name for file in group) for group in found]


class FingerprintTests(unittest.TestCase):
    def test_transparent_logo_matches_its_copy_on_a_white_and_on_a_black_background(self) -> None:
        logo = shrunken(ring, 120)
        self.assertEqual(groups(logo=logo, white=shrunken(ring, 120, background=255)), [["logo", "white"]])
        self.assertEqual(groups(logo=logo, black=shrunken(ring, 120, background=0)), [["black", "logo"]])

    def test_small_errors_of_a_compressed_copy_do_not_matter(self) -> None:
        clean, compressed = shrunken(ring, 120, background=255), shrunken(ring, 124, background=255, noise=9)
        self.assertEqual(groups(clean=clean, compressed=compressed), [["clean", "compressed"]])

    def test_two_different_logos_do_not_match(self) -> None:
        for background in (None, 0, 255):
            with self.subTest(background=background):
                self.assertEqual(groups(ring=shrunken(ring, 120, background), bars=shrunken(bars, 120, background)), [])

    def test_another_colour_is_another_picture(self) -> None:
        dark, light = shrunken(ring, 20, background=128), shrunken(ring, 230, background=128)
        self.assertEqual(groups(dark=dark, light=light), [])

    def test_empty_pictures_do_not_match(self) -> None:
        empty = shrunken(lambda x, y: False, 0, background=255)
        self.assertEqual(groups(first=empty, second=empty), [])


class SimilarTests(unittest.TestCase):
    def test_limit_of_shared_edges(self) -> None:
        self.assertEqual(SIMILAR_PICTURE_SHARE, 0.9)
        whole = (1 << 100) - 1
        for shared, expected in ((90, 1), (89, 0)):
            with self.subTest(shared=shared):
                part = (1 << shared) - 1
                self.assertEqual(
                    len(similar({Path("a"): Fingerprint(whole, 0), Path("b"): Fingerprint(part, 0)})), expected
                )

    def test_picture_needs_some_edges(self) -> None:
        for edges, expected in ((MIN_EDGES, 1), (MIN_EDGES - 1, 0)):
            same = Fingerprint((1 << edges) - 1, 0)
            with self.subTest(edges=edges):
                self.assertEqual(len(similar({Path("a"): same, Path("b"): same})), expected)

    def test_matches_on_different_backgrounds_become_one_group(self) -> None:
        first, second = (1 << 200) - (1 << 100), (1 << 100) - 1
        prints = {
            Path("black"): Fingerprint(first, 0),
            Path("logo"): Fingerprint(first, second),
            Path("white"): Fingerprint(0, second),
            Path("other"): Fingerprint(first << 300, second << 300),
        }
        self.assertEqual(similar(prints), [{Path("black"), Path("logo"), Path("white")}])

    def test_no_pictures_give_no_groups(self) -> None:
        self.assertEqual(similar({}), [])


if __name__ == "__main__":
    unittest.main()
