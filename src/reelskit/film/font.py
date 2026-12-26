"""Finds the characters that a TrueType or OpenType font cannot draw, and measures the others."""

from __future__ import annotations

import re
import struct
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import BinaryIO

MAX_TABLE_BYTES = 16 * 1024 * 1024
MAX_LISTED = 10
_COLLECTION = b"ttcf"
_SIGNATURES = (b"\0\1\0\0", b"OTTO", b"true")
_UNICODE_TABLES = ((3, 10), (0, 4), (3, 1), (0, 6), (0, 3), (0, 2), (0, 1), (0, 0))
_HIDDEN = re.compile(
    "[\u00ad\u034f\u061c\u17b4\u17b5\u180b-\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\ufe00-\ufe0f\ufeff\ufff0-\ufff8\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_VISIBLE_SPACE = "\u1680"
_NO_BREAK_HYPHEN, _HYPHEN = "\u2011", "\u2010"
_TAB_SPACES = 4

type GlyphLookup = Callable[[int], int]
type Tables = Mapping[bytes, tuple[int, int]]


class FontError(ValueError):
    """A font file whose characters cannot be read. The message continues a sentence that starts with its name."""


@dataclass(frozen=True, slots=True)
class Font:
    """Characters of a font. ``glyph`` returns 0, the empty box, for a code point that the font does not have.

    ``advances`` holds the width of each glyph as a part of the font size. All later glyphs are as wide as the last.
    """

    glyph: GlyphLookup
    advances: Sequence[float] = ()

    def missing(self, text: str) -> list[str]:
        """Return the characters that would become boxes, each once. Accents can be separate or part of the letter."""
        found: dict[str, None] = {}
        for cluster in (cluster for line in text.splitlines() for cluster in _clusters(line)):
            if not all(map(self._draws, cluster)):
                composed = unicodedata.normalize("NFC", cluster)
                found |= dict.fromkeys(char for char in composed if not self._draws(char))
        return list(found)

    def width(self, line: str, size: int) -> float | None:
        """Return the width of a line in pixels, or None when the font does not say how wide its characters are.

        ffmpeg also moves pairs of letters closer together or apart, and the sum of their widths leaves that out.
        """
        if not self.advances:
            return None
        last = len(self.advances) - 1
        glyphs = (glyph for char in line if not unicodedata.combining(char) for glyph in self._glyphs(char))
        return size * sum(self.advances[min(glyph, last)] for glyph in glyphs)

    def _draws(self, char: str) -> bool:
        return all(self._glyphs(char))

    def _glyphs(self, char: str) -> list[int]:
        """Follow HarfBuzz, which ffmpeg and browsers use: it hides some characters and builds others from parts."""
        if _HIDDEN.match(char):
            return []
        if glyph := self.glyph(ord(char)):
            return [glyph]
        if char == "\t":
            return [self.glyph(ord(" "))] * _TAB_SPACES
        if unicodedata.category(char) == "Zs" and char != _VISIBLE_SPACE:
            return [self.glyph(ord(" "))]
        if char == _NO_BREAK_HYPHEN:
            return [self.glyph(ord(_HYPHEN))]
        parts = unicodedata.decomposition(char)
        if not parts or parts.startswith("<"):
            return [0]
        return [glyph for part in parts.split() for glyph in self._glyphs(chr(int(part, 16)))]


def _clusters(line: str) -> list[str]:
    """Split a line into letters together with the combining accents that follow them."""
    found: list[str] = []
    for char in line:
        if found and unicodedata.combining(char):
            found[-1] += char
        else:
            found.append(char)
    return found


def _read(file: BinaryIO, offset: int, size: int) -> bytes:
    if size > MAX_TABLE_BYTES:
        raise FontError("is damaged")
    file.seek(offset)
    data = file.read(size)
    if len(data) < size:
        raise FontError("is cut off")
    return data


def _tables(file: BinaryIO) -> Tables:
    """Return the offset and the size of every table of a font, or of the first font in a collection."""
    start, head = 0, file.read(12)
    if head.startswith(_COLLECTION):
        start = int.from_bytes(_read(file, 12, 4))
        head = _read(file, start, 12)
    if not head.startswith(_SIGNATURES):
        raise FontError("is not a TrueType or OpenType font")
    (count,) = struct.unpack_from(">H", head, 4)
    records = struct.iter_unpack(">4s3L", _read(file, start + 12, count * 16))
    return {tag: (offset, size) for tag, _, offset, size in records}


def _character_table(file: BinaryIO, tables: Tables) -> bytes:
    if b"cmap" not in tables:
        raise FontError("has no table of characters")
    return _read(file, *tables[b"cmap"])


def _advances(file: BinaryIO, tables: Tables) -> tuple[float, ...]:
    """Return the widths of the glyphs. A font without a usable table of widths can still name its characters."""
    try:
        head, header, metrics = (_read(file, *tables[tag]) for tag in (b"head", b"hhea", b"hmtx"))
        (units,), (count,) = struct.unpack_from(">H", head, 18), struct.unpack_from(">H", header, 34)
        return tuple(width / units for width, _ in struct.iter_unpack(">HH", metrics[: count * 4]))
    except KeyError, FontError, struct.error, ZeroDivisionError:
        return ()


def _segments(table: bytes) -> GlyphLookup:
    """Read subtable format 4, which holds the characters up to U+FFFF."""
    (size,) = struct.unpack_from(">H", table, 6)
    columns = (14, 16 + size, 16 + size * 2, 16 + size * 3)
    ends, starts, shifts, offsets = (struct.unpack_from(f">{size // 2}H", table, column) for column in columns)

    def glyph(code: int) -> int:
        index = next((index for index, end in enumerate(ends) if code <= end), None)
        if index is None or code < starts[index]:
            return 0
        if not offsets[index]:
            return int(code + shifts[index]) & 0xFFFF
        place = 16 + size * 3 + index * 2 + offsets[index] + (code - starts[index]) * 2
        number = int.from_bytes(table[place : place + 2])
        return int(number + shifts[index]) & 0xFFFF if number else 0

    return glyph


def _groups(table: bytes) -> GlyphLookup:
    """Read subtable format 12, which holds every Unicode character."""
    (count,) = struct.unpack_from(">L", table, 12)
    groups = tuple(batched(struct.unpack_from(f">{count * 3}L", table, 16), 3, strict=True))

    def glyph(code: int) -> int:
        return next((first + code - start for start, end, first in groups if start <= code <= end), 0)

    return glyph


_FORMATS = {4: _segments, 12: _groups}


def _lookup(table: bytes) -> GlyphLookup:
    """Choose the subtable that FreeType uses: the largest range first, then the one made for Windows.

    ffmpeg draws only boxes with a font that has no Unicode subtable, for example Wingdings.
    """
    (count,) = struct.unpack_from(">H", table, 2)
    records = struct.iter_unpack(">HHL", table[4 : 4 + count * 8])
    offsets = {(platform, encoding): offset for platform, encoding, offset in records}
    best = next((offsets[key] for key in _UNICODE_TABLES if key in offsets), None)
    if best is None:
        return lambda code: 0
    read = _FORMATS.get(struct.unpack_from(">H", table, best)[0])
    if read is None:
        raise FontError("has its table of characters in an unknown format")
    return read(table[best:])


def load_font(path: Path) -> Font:
    """Read the characters of a font file and their widths. The other tables, which hold the shapes, are not loaded."""
    try:
        with path.open("rb") as file:
            tables = _tables(file)
            return Font(_lookup(_character_table(file, tables)), _advances(file, tables))
    except OSError as error:
        raise FontError(f"cannot be opened: {error.strerror}") from None
    except struct.error:
        raise FontError("is damaged") from None


def readable_font(path: Path) -> Font | None:
    try:
        return load_font(path)
    except FontError:
        return None


def describe(font: str, characters: Sequence[str], place: str = "") -> str:
    """Say what is missing in a font. The codes are for consoles that cannot show the characters either."""
    names = [f"{char} (U+{ord(char):04X})" if _is_visible(char) else f"U+{ord(char):04X}" for char in characters]
    rest = len(names) - MAX_LISTED
    listed = ", ".join(names[:MAX_LISTED]) + (f" and {rest} more" if rest > 0 else "")
    return f"characters missing in {font}{place}, use another font or change the text: {listed}"


def _is_visible(char: str) -> bool:
    return char.isprintable() and not char.isspace() and not unicodedata.combining(char)
