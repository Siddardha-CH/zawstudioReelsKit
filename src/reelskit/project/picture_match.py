"""Finds the same picture in another size or format."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import batched, chain
from pathlib import Path
from typing import NamedTuple

from reelskit.delivery.video_input import picture_input
from reelskit.standards import SIMILAR_PICTURE_SHARE

PICTURE_TYPES = frozenset({".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})
WITHOUT_TRANSPARENCY = frozenset({".jpeg", ".jpg"})
GRID = 16
VISIBLE_STEP = 12
MIN_EDGES = 32
BATCH = 4
WORKERS = 8
_SIDE = GRID + 1
_PLANE = _SIDE * _SIDE
_CELLS = [row * _SIDE + column for row in range(GRID) for column in range(GRID)]


class Fingerprint(NamedTuple):
    """The edges between the cells of a shrunken picture, two bits for each, on a black and on a white background.

    With both backgrounds a transparent logo matches its JPEG copy, whatever colour the copy got behind it.
    """

    on_black: int
    on_white: int


def _step(cell: int, neighbour: int) -> str:
    if abs(neighbour - cell) <= VISIBLE_STEP:
        return "00"
    return "10" if neighbour > cell else "01"


def _edges(colors: Iterable[bytes]) -> int:
    steps = (_step(plane[at], plane[near]) for plane in colors for at in _CELLS for near in (at + 1, at + _SIDE))
    return int("".join(steps), 2)


def fingerprint(pixels: bytes) -> Fingerprint:
    """Read three colour planes, already multiplied by the transparency, and the plane of the transparency itself."""
    *colors, alpha = (pixels[start : start + _PLANE] for start in range(0, len(pixels), _PLANE))
    on_white = [bytes(min(color + 255 - a, 255) for color, a in zip(plane, alpha, strict=True)) for plane in colors]
    return Fingerprint(_edges(colors), _edges(on_white))


def _shrink_command(files: Sequence[Path]) -> list[str]:
    command = ["ffmpeg", "-v", "error", "-filter_complex_threads", "1"]
    graph: list[str] = []
    for index, file in enumerate(files):
        command += ["-threads", "1", *picture_input(file)]
        blend = "" if file.suffix.lower() in WITHOUT_TRANSPARENCY else "format=gbrap,premultiply=inplace=1,"
        shrink = f"{blend}scale={_SIDE}:{_SIDE}:flags=area,setsar=1,format=gbrap"
        graph.append(f"[{index}:v:0]trim=end_frame=1,{shrink},setpts=0[p{index}]")
    graph.append("".join(f"[p{index}]" for index in range(len(files))) + f"concat=n={len(files)}[out]")
    command += ["-filter_complex", ";".join(graph), "-map", "[out]", "-fps_mode", "passthrough"]
    return [*command, "-f", "rawvideo", "-"]


def _shrink(files: Sequence[Path]) -> list[bytes | None]:
    """Return the pixels of small copies. A damaged file stops ffmpeg, so its batch is halved until it is alone."""
    result = subprocess.run(_shrink_command(files), stdin=subprocess.DEVNULL, capture_output=True, check=False)
    pixels, size = result.stdout, _PLANE * 4
    if len(pixels) == size * len(files):
        return [pixels[start : start + size] for start in range(0, len(pixels), size)]
    if len(files) == 1:
        return [None]
    middle = len(files) // 2
    return _shrink(files[:middle]) + _shrink(files[middle:])


def fingerprints(files: Sequence[Path]) -> dict[Path, Fingerprint | None]:
    """Shrink every picture with ffmpeg. A file that it cannot read gets None."""
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        small = chain.from_iterable(pool.map(_shrink, batched(files, BATCH, strict=False)))
        return {
            file: None if pixels is None else fingerprint(pixels) for file, pixels in zip(files, small, strict=True)
        }


def _pairs(edges: Mapping[Path, int]) -> Iterator[tuple[Path, Path]]:
    """Yield pictures that share enough edges. Sorted by their number, most pairs need no comparison at all."""
    known = sorted((bits.bit_count(), file, bits) for file, bits in edges.items() if bits.bit_count() >= MIN_EDGES)
    for index, (fewer, first, bits) in enumerate(known):
        for more, second, others in known[index + 1 :]:
            if fewer < SIMILAR_PICTURE_SHARE * more:
                break
            shared = (bits & others).bit_count()
            if shared >= SIMILAR_PICTURE_SHARE * (fewer + more - shared):
                yield first, second


def similar(prints: Mapping[Path, Fingerprint]) -> list[set[Path]]:
    """Group pictures that look the same on a black or on a white background. A nearly empty picture matches nothing."""
    groups: list[set[Path]] = []
    for edges in zip(*prints.values(), strict=True):
        for pair in _pairs(dict(zip(prints, edges, strict=True))):
            touched = [group for group in groups if not group.isdisjoint(pair)]
            groups = [group for group in groups if group.isdisjoint(pair)] + [set(pair).union(*touched)]
    return groups
