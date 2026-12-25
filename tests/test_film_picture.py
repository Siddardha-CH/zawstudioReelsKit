import struct
import tempfile
import unittest
from pathlib import Path

from reelskit.film.picture import picture_size, scaled_height
from support import touch

PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 600, 401)
JPEG_START = b"\xff\xd8"


def segment(marker: int, content: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(content) + 2) + content


def frame(marker: int = 0xC0, size: tuple[int, int] = (600, 401)) -> bytes:
    width, height = size
    return segment(marker, struct.pack(">BHHB", 8, height, width, 3) + bytes(9))


def exif(orientation: int, order: str = "<") -> bytes:
    mark = b"II*\0" if order == "<" else b"MM\0*"
    camera, turn = (
        struct.pack(f"{order}HHIHH", tag, 3, 1, value, 0) for tag, value in ((0x100, 6), (0x112, orientation))
    )
    return segment(0xE1, b"Exif\0\0" + mark + struct.pack(f"{order}IH", 8, 2) + camera + turn + bytes(4))


def webp(kind: bytes, content: bytes) -> bytes:
    return b"RIFF" + bytes(4) + b"WEBP" + kind + struct.pack("<I", len(content)) + content


class PictureSizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def size_of(self, content: bytes, name: str = "logo.png") -> tuple[int, int] | None:
        return picture_size(touch(self.folder / name, content))

    def test_png_and_webp_sizes_are_read(self) -> None:
        pictures = {
            "png": PNG,
            "webp with loss": webp(b"VP8 ", b"\x30\x01\x00\x9d\x01\x2a" + struct.pack("<HH", 600 | 1 << 14, 401)),
            "webp without loss": webp(b"VP8L", b"\x2f" + struct.pack("<I", 599 | 400 << 14 | 1 << 28) + bytes(5)),
            "webp with extras": webp(b"VP8X", bytes(4) + (599).to_bytes(3, "little") + (400).to_bytes(3, "little")),
        }
        for name, content in pictures.items():
            with self.subTest(name):
                self.assertEqual(self.size_of(content), (600, 401))

    def test_jpeg_size_comes_from_its_frame_header(self) -> None:
        preview = segment(0xE1, b"http" + JPEG_START + frame(size=(160, 120)))
        tables = segment(0xC4, bytes(20))
        pictures = {
            "baseline": frame(),
            "progressive": frame(0xC2),
            "after a preview and tables": preview + tables + frame(),
            "after fill bytes": b"\xff\xff" + frame(),
        }
        for name, content in pictures.items():
            with self.subTest(name):
                self.assertEqual(self.size_of(JPEG_START + content), (600, 401))

    def test_photo_turned_by_its_exif_data_swaps_width_and_height(self) -> None:
        for order in "<>":
            for orientation in range(1, 9):
                with self.subTest(order=order, orientation=orientation):
                    expected = (401, 600) if orientation >= 5 else (600, 401)
                    self.assertEqual(self.size_of(JPEG_START + exif(orientation, order) + frame()), expected)
        cut = segment(0xE1, b"Exif\0\0II*\0\xff\xff\0\0")
        self.assertEqual(self.size_of(JPEG_START + cut + frame()), (600, 401))

    def test_the_content_counts_and_not_the_extension(self) -> None:
        self.assertEqual(self.size_of(JPEG_START + frame(), "logo.png"), (600, 401))
        self.assertEqual(self.size_of(PNG, "logo.dat"), (600, 401))

    def test_file_without_a_readable_size_gives_none(self) -> None:
        photo = JPEG_START + exif(6) + frame()
        files = {
            "empty": b"",
            "text": b"not a picture at all, only text",
            "bmp": b"BM" + bytes(60),
            "zero width": PNG[:16] + struct.pack(">II", 0, 401),
            "no frame header": JPEG_START + segment(0xE0, bytes(14)) + b"\xff\xd9",
            "unknown webp": webp(b"ALPH", bytes(20)),
        }
        files |= {f"png cut to {length} bytes": PNG[:length] for length in range(len(PNG))}
        files |= {f"jpeg cut to {length} bytes": photo[:length] for length in range(len(photo) - 10)}
        files |= {f"webp cut to {length} bytes": webp(b"VP8X", bytes(10))[:length] for length in range(30)}
        for name, content in files.items():
            with self.subTest(name):
                self.assertIsNone(self.size_of(content))
        self.assertIsNone(picture_size(self.folder / "missing.png"))
        self.assertIsNone(picture_size(self.folder))


class ScaledHeightTests(unittest.TestCase):
    def test_height_is_rounded_like_ffmpeg_does(self) -> None:
        measured = {
            (600, 401): {1: 1, 2: 1, 7: 5, 100: 67, 150: 100, 300: 201, 600: 401},
            (3000, 10): {149: 10, 150: 1, 151: 1, 300: 1},
            (10, 3000): {1: 300, 3: 900, 5: 1500},
        }
        for size, heights in measured.items():
            for width, height in heights.items():
                with self.subTest(size=size, width=width):
                    self.assertEqual(scaled_height(size, width), height)


if __name__ == "__main__":
    unittest.main()
