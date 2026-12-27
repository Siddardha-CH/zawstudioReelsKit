"""Measures how much a camera shakes, from the way that small parts of the picture take.

ffmpeg reduces every picture to lines of gray values. Such a line moves from picture to picture as far as the camera
turns. A part is small, so somebody who moves in front of a steady camera does not fill all of them.
"""

from __future__ import annotations

from array import array
from collections.abc import Iterator, Sequence
from itertools import accumulate, pairwise, product
from math import sqrt, sumprod
from operator import sub

PICTURES_PER_S = 15
SIDE, PARTS = 96, 4
LENGTH, PICTURE = SIDE // PARTS, SIDE * PARTS * 2
FARTHEST = 6
NEIGHBORS = 3
LEAST_DETAIL = (0.004 * 65_535) ** 2
QUIET_PART = 1
_LINE = f"scale={SIDE}:{PARTS}:flags=area"
FILTERS = (
    f"fps={PICTURES_PER_S},scale={SIDE}:{SIDE}:flags=area,format=gray16le,split[upright][turned];"
    f"[upright]{_LINE}[rows];[turned]transpose,{_LINE}[columns];[rows][columns]vstack"
)

type Line = array[int]


def _parts(pixels: bytes) -> Iterator[tuple[list[Line], list[Line]]]:
    """Give the lines of each part in all pictures, first the ones from left to right, then from top to bottom."""
    values = array("H", pixels)
    starts = range(0, len(values), PICTURE)
    for row, column in product(range(PARTS), repeat=2):
        across, down = row * SIDE + column * LENGTH, (PARTS + column) * SIDE + row * LENGTH
        lines = [[values[start + first : start + first + LENGTH] for start in starts] for first in (across, down)]
        yield lines[0], lines[1]


def _spread(values: Sequence[int]) -> float:
    return sumprod(values, values) / len(values) - (sum(values) / len(values)) ** 2


def _misfit(before: Line, after: Line, step: int) -> float:
    """Compare two lines after a move by whole pixels. Light that changes everywhere at once makes no difference."""
    kept, moved = before[max(0, -step) : LENGTH - max(0, step)], after[max(0, step) : LENGTH + min(0, step)]
    return _spread(list(map(sub, moved, kept, strict=True)))


def _move(before: Line, after: Line) -> float | None:
    """Return how many pixels a line moved, or None without detail. The best place lies between two whole pixels."""
    if _spread(before) < LEAST_DETAIL:
        return None
    steps = range(-FARTHEST, FARTHEST + 1)
    misfits = [_misfit(before, after, step) for step in steps]
    best = min(range(len(steps)), key=misfits.__getitem__)
    if not 0 < best < len(steps) - 1:
        return steps[best]
    left, middle, right = misfits[best - 1 : best + 2]
    bend = left - 2 * middle + right
    return steps[best] + ((left - right) / (2 * bend) if bend > 0 else 0)


def _way(lines: Sequence[Line]) -> list[float] | None:
    moves = [_move(before, after) for before, after in pairwise(lines)]
    if moves.count(None) * 2 > len(moves):
        return None
    return list(accumulate((move or 0 for move in moves), initial=0.0))


def _roughness(way: Sequence[float]) -> float:
    """Compare a way with its average over half a second, which a calm pan follows and a shake does not."""
    total = 0.0
    for index, place in enumerate(way):
        near = min(NEIGHBORS, index, len(way) - 1 - index)
        around = way[index - near : index + near + 1]
        total += (place - sum(around) / len(around)) ** 2
    return total / len(way)


def camera_shake(pixels: bytes) -> float | None:
    """Return the usual distance from a calm way in percent of the picture, or None for a picture without detail."""
    shakes = []
    for lines in _parts(pixels):
        across, down = map(_way, lines)
        if across is not None and down is not None:
            shakes.append(sqrt(_roughness(across) + _roughness(down)))
    return 100 * sorted(shakes)[min(QUIET_PART, len(shakes) - 1)] / SIDE if shakes else None
