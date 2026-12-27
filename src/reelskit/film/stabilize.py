"""Steady a shaky clip. ffmpeg measures how the camera moved, and this module plans a calmer path for it.

The automatic zoom of ``vidstabtransform`` leaves out the rotation and the largest moves, so an empty border could stay.
The zoom that covers every picture is computed here instead.
"""

from __future__ import annotations

import math
import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import accumulate
from pathlib import Path

from reelskit.delivery.output import replacing
from reelskit.standards import DEFAULT_STABILIZE, MAX_STABILIZE_ZOOM, STABILIZE_SMOOTHING_S

FILTERS = ("vidstabdetect", "vidstabtransform")
CACHE = Path("work/.cache/stabilize")
ANALYSIS_LINES = 540
EDGE_PX = 3
WEAKER = 0.8
_FOUND = "found.trf"
_MOVEMENTS = "global_motions.trf"

type Move = tuple[float, float, float]
type Runner = Callable[[list[str], Path], None]


def strength(value: object) -> float:
    """Return how strongly to steady a clip, from 0 (not at all) to 1."""
    if isinstance(value, bool):
        return DEFAULT_STABILIZE if value else 0.0
    if isinstance(value, (int, float)) and 0 <= value <= 1:
        return float(value)
    raise ValueError("stabilize must be true, false or a number from 0 to 1")


@dataclass(frozen=True, slots=True)
class Shot:
    """The pictures of a clip that a film shows. ``size`` is the upright size in pixels.

    ``opening`` are the arguments of ffmpeg that open the video, and ``frame_rate`` the filters that pick the pictures.
    """

    file: Path
    opening: Sequence[str]
    frame_rate: Sequence[str]
    size: tuple[int, int]
    frames: int
    fps: int


@dataclass(frozen=True, slots=True)
class Plan:
    """How to move every picture, in pixels and radians. ``visible`` is the share of the picture that stays in view.

    ``used`` is lower than ``asked`` when the full strength needs more zoom than allowed.
    """

    moves: tuple[Move, ...]
    visible: float
    asked: float
    used: float

    @property
    def zoom(self) -> float:
        return 1 / self.visible - 1

    def save(self, file: Path, first: int = 0) -> None:
        """Write the moves from one picture on for ``vidstabtransform``, one line for each picture."""
        zoom = 100 * (1 - self.visible)
        lines = (f"{n} {x:.4f} {y:.4f} {a:.7f} {zoom:.5f} 0\n" for n, (x, y, a) in enumerate(self.moves[first:]))
        file.write_text("".join(lines), encoding="ascii")


type SteadyReport = Callable[[Sequence[tuple[str, Plan]]], None]


def without_filters(clip: str, missing: Sequence[str]) -> str:
    """Say what to do when ffmpeg cannot stabilize a clip."""
    reason = f"because this ffmpeg has no {' and '.join(missing)}"
    return f"{clip} cannot be stabilized, {reason}. Install a full build of ffmpeg or set stabilize to false"


def transform(file_name: str) -> list[str]:
    """Return the filters that apply the moves of a file as they are. The file is in the folder where ffmpeg runs.

    ``vidstabtransform`` crashes on RGB pictures, which the conversion of HDR gives, so they become YUV first.
    """
    return [
        "scale=flags=accurate_rnd+full_chroma_int+full_chroma_inp",
        "format=yuv420p|yuv422p|yuv444p",
        f"vidstabtransform=input={file_name}:relative=0:smoothing=0:optzoom=0:interpol=bicubic",
    ]


def _reduced(size: tuple[int, int]) -> tuple[int, int]:
    factor = min(1.0, ANALYSIS_LINES / min(size))
    return round(size[0] * factor), round(size[1] * factor)


def _commands(shot: Shot) -> list[list[str]]:
    """Return the arguments that find the movement in small gray pictures and then write it as numbers.

    The second step reads only the result of the first one, so one empty picture is enough for it.
    """
    width, height = _reduced(shot.size)
    small = f"scale={width}:{height}:flags=area,format=gray"
    find = ",".join([*shot.frame_rate, small, f"vidstabdetect=result={_FOUND}:shakiness=8:accuracy=15"])
    sink = ["-fps_mode", "passthrough", "-f", "null", "-"]
    empty = ["-f", "lavfi", "-i", f"color=s={width}x{height}"]
    return [
        [*shot.opening, "-map", "0:V:0", "-vf", find, "-frames:v", str(shot.frames), *sink],
        [*empty, "-vf", f"format=gray,vidstabtransform=input={_FOUND}:debug=1", "-frames:v", "1", *sink],
    ]


def _saved_file(shot: Shot, commands: list[list[str]], root: Path) -> Path:
    """Name the result after everything that it depends on. A changed video, start or frame rate gets a new one."""
    state = shot.file.stat()
    key = repr((str(shot.file), state.st_size, state.st_mtime_ns, commands))
    return root / CACHE / f"{sha256(key.encode()).hexdigest()[:32]}.trf"


def _measured(shot: Shot, root: Path, run: Runner) -> str:
    """Return the movements as ffmpeg wrote them, from the cache when the same pictures were measured before."""
    commands = _commands(shot)
    saved = _saved_file(shot, commands, root)
    if saved.is_file() and (text := saved.read_text(encoding="ascii")):
        return text
    with tempfile.TemporaryDirectory(prefix="reels-stabilize-") as temporary, replacing(saved) as target:
        folder = Path(temporary)
        for arguments in commands:
            run(arguments, folder)
        shutil.copyfile(folder / _MOVEMENTS, target)
    return saved.read_text(encoding="ascii")


def _movements(text: str, scale: tuple[float, float]) -> list[Move | None]:
    """Read the movement from each picture to the next one, or None for a picture that does not match the one before."""
    rows = (line.split() for line in text.splitlines() if not line.startswith("#"))
    return [
        (float(x) * scale[0], float(y) * scale[1], float(angle)) if lost == "0" else None
        for _, x, y, angle, _, lost in rows
    ]


def _paths(movements: Sequence[Move | None]) -> list[list[Move]]:
    """Add up the movements. A picture without a match, for example after a cut, begins a new path."""
    starts = [index for index, movement in enumerate(movements) if movement is None or index == 0]
    ends = [*starts, len(movements)][1:]
    still = (0.0, 0.0, 0.0)
    return [
        list(accumulate((move or still for move in movements[start + 1 : end]), _added, initial=still))
        for start, end in zip(starts, ends, strict=True)
    ]


def _added(first: Move, second: Move) -> Move:
    return first[0] + second[0], first[1] + second[1], first[2] + second[2]


def _smooth(values: Sequence[float], sigma: float) -> list[float]:
    """Return a Gaussian average. Beyond its ends the path goes on as its own reflection through the end point.

    So the first and the last picture stay in their places, and an even pan keeps its speed.
    """
    reach = min(math.ceil(3 * sigma), len(values) - 1)
    before = [2 * values[0] - values[step] for step in range(reach, 0, -1)]
    after = [2 * values[-1] - values[-1 - step] for step in range(1, reach + 1)]
    path = [*before, *values, *after]
    weights = [math.exp(-((step / sigma) ** 2) / 2) for step in range(-reach, reach + 1)]
    total = sum(weights)
    return [
        sum(weight * value for weight, value in zip(weights, path[first : first + len(weights)], strict=True)) / total
        for first in range(len(values))
    ]


def _moves(paths: Sequence[Sequence[Move]], sigma: float) -> list[Move]:
    """Return the way from the calm path to the real one, which is what ``vidstabtransform`` takes away."""
    moves: list[Move] = []
    for path in paths:
        across, down, angles = (
            [real - calm for real, calm in zip(axis, _smooth(axis, sigma), strict=True)]
            for axis in zip(*path, strict=True)
        )
        moves += zip(across, down, angles, strict=True)
    return moves


def _visible(move: Move, size: tuple[int, int]) -> float:
    """Return the largest share of the picture that has no empty border after a move."""
    if not any(move):
        return 1.0
    x, y, angle = move
    width, height = size[0] / 2, size[1] / 2
    along, aside = abs(math.cos(angle)), abs(math.sin(angle))
    return min(
        (width - EDGE_PX - abs(x)) / (along * width + aside * height),
        (height - EDGE_PX - abs(y)) / (along * height + aside * width),
    )


def plan(movements: Sequence[Move | None], size: tuple[int, int], fps: int, asked: float) -> Plan:
    """Smooth the path of the camera, more weakly when a strong shake would need too much zoom."""
    paths, used = _paths(movements), asked
    while True:
        moves = _moves(paths, used * STABILIZE_SMOOTHING_S * fps)
        visible = min((_visible(move, size) for move in moves), default=1.0)
        if visible * (1 + MAX_STABILIZE_ZOOM) >= 1:
            return Plan(tuple(moves), visible, asked, used)
        used *= WEAKER


def steady(shot: Shot, asked: float, root: Path, run: Runner) -> Plan:
    """Measure the movement of the camera, or take it from the cache, and plan its calmer path."""
    small = _reduced(shot.size)
    scale = shot.size[0] / small[0], shot.size[1] / small[1]
    return plan(_movements(_measured(shot, root, run), scale), shot.size, shot.fps, asked)
