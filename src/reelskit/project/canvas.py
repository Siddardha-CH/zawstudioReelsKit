"""Draws shapes and texts with the standard library and ffmpeg, so a picture needs no extra package."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unicodedata
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from itertools import batched
from pathlib import Path

from reelskit.delivery.output import replacing
from reelskit.delivery.runner import run_ffmpeg
from reelskit.film.font import FontError, load_font

LABELS_PER_RUN = 100
WIDE_LETTERS, NARROW_LETTERS = "mwMW@%", "iljtfI.,:;'|!()[] "
FONT_NAMES = (
    "segoeui.ttf",
    "arial.ttf",
    "Arial.ttf",
    "DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "NotoSans-Regular.ttf",
    "Arial Unicode.ttf",
    "NotoSansCJK-Regular.ttc",
    "msyh.ttc",
    "malgun.ttf",
)


@dataclass(frozen=True, slots=True)
class Label:
    """Text on the canvas. ``anchor`` is the part of its width on the left of ``x``: 0, 0.5 or 1."""

    x: int
    baseline: int
    text: str
    size: int
    color: str
    anchor: float = 0

    def filter(self, file: str) -> str:
        place = f"x={self.x}-text_w*{self.anchor:g}:y={self.baseline}-ascent"
        color = self.color.replace("#", "0x")
        return f"drawtext=fontfile=font:textfile={file}:expansion=none:fontsize={self.size}:fontcolor={color}:{place}"


class Canvas:
    """White picture that grows downwards. Colors are written as ``#RRGGBB``."""

    def __init__(self, width: int) -> None:
        self.width = width
        self.height = 0
        self.labels: list[Label] = []
        self._planes = (bytearray(), bytearray(), bytearray())

    def add_space(self, height: int) -> int:
        """Add white rows at the bottom and return the first of them."""
        top = self.height
        for plane in self._planes:
            plane.extend(b"\xff" * (self.width * height))
        self.height += height
        return top

    def color_at(self, x: int, y: int) -> str:
        green, blue, red = (plane[y * self.width + x] for plane in self._planes)
        return f"#{red:02X}{green:02X}{blue:02X}"

    def rectangle(self, x: int, y: int, width: int, height: int, color: str) -> None:
        """Fill a rectangle. The part outside the canvas is not drawn."""
        left, right = max(x, 0), min(x + width, self.width)
        rows = range(max(y, 0), min(y + height, self.height))
        if left >= right or not rows:
            return
        red, green, blue = bytes.fromhex(color.removeprefix("#"))
        for plane, value in zip(self._planes, (green, blue, red), strict=True):
            if len(rows) > right - left:
                for column in range(left, right):
                    after = rows.stop * self.width + column
                    plane[rows.start * self.width + column : after : self.width] = bytes([value]) * len(rows)
            else:
                for row in rows:
                    plane[row * self.width + left : row * self.width + right] = bytes([value]) * (right - left)

    def picture(self, x: int, y: int, width: int, pixels: bytes) -> None:
        """Copy a picture with the pixel format ``gbrp``, which must fit into the canvas."""
        size = len(pixels) // 3
        for plane, start in zip(self._planes, range(0, len(pixels), size), strict=True):
            for row in range(size // width):
                target, source = (y + row) * self.width + x, start + row * width
                plane[target : target + width] = pixels[source : source + width]

    def triangle(self, x: int, y: int, size: int, color: str) -> None:
        """Draw an arrow head whose tip points down at ``x``, ``size`` pixels under ``y``."""
        for row in range(size):
            half = (size - 1 - row) // 2
            self.rectangle(x - half, y + row, 2 * half + 1, 1, color)

    def dashes(self, x: int, y: int, width: int, color: str) -> None:
        for start in range(x, x + width, 12):
            self.rectangle(start, y, min(7, x + width - start), 1, color)

    def save(self, out: Path, font: Path) -> Path:
        """Write the texts and save the canvas as PNG."""
        source = ("-f", "rawvideo", "-pixel_format", "gbrp", "-video_size", f"{self.width}x{self.height}", "-i", "-")
        pixels = b"".join(self._planes)
        with tempfile.TemporaryDirectory(prefix="reels-canvas-") as temporary:
            folder = Path(temporary)
            shutil.copyfile(font, folder / "font")
            for labels in batched(filter(lambda label: label.text.strip(), self.labels), LABELS_PER_RUN, strict=False):
                for index, label in enumerate(labels):
                    (folder / f"{index}.txt").write_text(label.text, encoding="utf-8")
                filters = ",".join(label.filter(f"{index}.txt") for index, label in enumerate(labels))
                result = ("-vf", filters, "-f", "rawvideo", "-pix_fmt", "gbrp", "-")
                pixels = run_ffmpeg(*source, *result, data=pixels, folder=folder)
        with replacing(out) as target:
            run_ffmpeg(*source, "-frames:v", "1", "-update", "1", "-pix_fmt", "rgb24", target, data=pixels)
        return out


def _letter_width(letter: str) -> float:
    if unicodedata.combining(letter):
        return 0
    if letter in WIDE_LETTERS or unicodedata.east_asian_width(letter) in "WF":
        return 1
    if letter in NARROW_LETTERS:
        return 0.4
    return 0.73 if letter.isupper() else 0.62


def text_width(text: str, size: int) -> int:
    """Estimate the width of a text in pixels. The letters of common fonts are the same width or narrower."""
    return round(sum(map(_letter_width, text)) * size)


def _shorten(text: str, width: int, size: int) -> str:
    if text_width(text, size) <= width:
        return text
    while text and text_width(f"{text}…", size) > width:
        text = text[:-1]
    return f"{text.rstrip()}…"


def wrap(text: str, width: int, size: int, lines: int) -> list[str]:
    """Break a text at spaces into a few lines and shorten what does not fit."""
    found: list[str] = []
    for word in text.split():
        longer = f"{found[-1]} {word}" if found else word
        if found and (text_width(longer, size) <= width or len(found) == lines):
            found[-1] = longer
        else:
            found.append(word)
    return [_shorten(line, width, size) for line in found]


def _font_folders() -> list[Path]:
    if sys.platform == "win32":
        return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts")]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]


def choose_font(texts: Iterable[str], folders: Iterable[Path] | None = None) -> Path:
    """Return the installed font that has the most characters of the texts."""
    letters = "".join(dict.fromkeys("".join(texts)))
    places = [folder for folder in (_font_folders() if folders is None else folders) if folder.is_dir()]
    missing: dict[Path, int] = {}
    for name in FONT_NAMES:
        for file in (file for folder in places for file in sorted(folder.rglob(name))):
            with suppress(FontError):
                missing[file] = len(load_font(file).missing(letters))
                if not missing[file]:
                    return file
    if not missing:
        raise FileNotFoundError("no font for the labels of the picture was found, install DejaVu Sans and try again")
    return min(missing, key=lambda file: missing[file])
