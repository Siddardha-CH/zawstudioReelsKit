from __future__ import annotations

import struct
from pathlib import Path
from typing import BinaryIO

JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
JPEG_EXIF = 0xE1
ORIENTATION_TAG = 0x0112


def _png_size(file: BinaryIO) -> tuple[int, int]:
    width, height = struct.unpack(">16xII", file.read(24))
    return width, height


def _is_turned(segment: bytes) -> bool:
    """Tell whether the EXIF data of a photo lays it on its side."""
    if not segment.startswith(b"Exif\0\0"):
        return False
    data = segment[6:]
    order = "<" if data.startswith(b"II") else ">"
    try:
        (table,) = struct.unpack_from(f"{order}4xI", data)
        (count,) = struct.unpack_from(f"{order}H", data, table)
        tags = dict(struct.unpack_from(f"{order}H6xH", data, table + 2 + 12 * index) for index in range(count))
    except struct.error:
        return False
    return tags.get(ORIENTATION_TAG) in range(5, 9)


def _jpeg_size(file: BinaryIO) -> tuple[int, int] | None:
    """Skip the segments before the frame header, which can hold a preview picture with its own size."""
    turned = False
    file.seek(2)
    while file.read(1) == b"\xff":
        while (marker := file.read(1)) == b"\xff":
            pass
        (length,) = struct.unpack(">H", file.read(2))
        following = file.tell() + length - 2
        if marker[0] in JPEG_FRAMES:
            height, width = struct.unpack(">xHH", file.read(5))
            return (height, width) if turned else (width, height)
        if marker[0] == JPEG_EXIF:
            turned = turned or _is_turned(file.read(max(length - 2, 0)))
        file.seek(following)
    return None


def _webp_size(file: BinaryIO) -> tuple[int, int] | None:
    header = file.read(30)
    if len(header) < 30:
        return None
    match header[12:16]:
        case b"VP8X":
            return int.from_bytes(header[24:27], "little") + 1, int.from_bytes(header[27:30], "little") + 1
        case b"VP8L":
            bits = int.from_bytes(header[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        case b"VP8 ":
            width, height = struct.unpack("<26xHH", header)
            return width & 0x3FFF, height & 0x3FFF
    return None


def picture_size(path: Path) -> tuple[int, int] | None:
    """Return the size at which ffmpeg opens a PNG, JPEG or WebP picture, or None when the file does not tell it."""
    size: tuple[int, int] | None = None
    try:
        with path.open("rb") as file:
            start = file.read(12)
            file.seek(0)
            if start.startswith(b"\x89PNG\r\n\x1a\n"):
                size = _png_size(file)
            elif start.startswith(b"\xff\xd8\xff"):
                size = _jpeg_size(file)
            elif start.startswith(b"RIFF") and start.endswith(b"WEBP"):
                size = _webp_size(file)
    except OSError, struct.error:
        return None
    return size if size is not None and min(size) > 0 else None


def scaled_height(size: tuple[int, int], width: int) -> int:
    """Return the height that ``scale=width:-1`` gives in ffmpeg, which keeps the old height when it rounds to 0."""
    return (2 * width * size[1] + size[0]) // (2 * size[0]) or size[1]
