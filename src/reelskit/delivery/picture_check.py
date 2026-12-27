"""Find black, frozen and silent parts in a finished film."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelskit.delivery.video_input import video_input
from reelskit.schema import build
from reelskit.standards import MAX_BLACK_S, MAX_DURATION_S, MAX_FROZEN_S, MAX_SILENT_S

BLACK, FROZEN, SILENT = "black", "frozen", "silent"
TITLES = {BLACK: "black picture", FROZEN: "frozen picture", SILENT: "silence"}
CHECK_WIDTH = 270
BLACK_SUM = 19
BLOCK_CHANGE = 64 * 6
WIDE_CHANGE = 64 * 3
SILENCE_DB = -60
TOLERANCE_S = 0.2
_KINDS = {"black": BLACK, "freeze": FROZEN, "silence": SILENT}
_FILTER_LINE = re.compile(r"^\[(?:Parsed_)?(?:black|freeze|silence)detect(?:_\d+)? @ .*", re.MULTILINE)
_MARK = re.compile(r"(black|freeze|silence)_(start|end): ?(\S+)")
_LENGTH = re.compile(r"^  Duration: (\d+):(\d+):([\d.]+)", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Part:
    """Part of a film between two moments, in seconds."""

    kind: str
    start: float
    end: float

    def __post_init__(self) -> None:
        if self.kind not in TITLES:
            raise ValueError(f"kind must be one of: {', '.join(TITLES)}")
        if not 0 <= self.start < self.end:
            raise ValueError("start must be 0 or more and lower than end")

    def __str__(self) -> str:
        return f"{TITLES[self.kind]} from {self.start:.1f} s to {self.end:.1f} s"


@dataclass(frozen=True, slots=True)
class _Allowance:
    allowed_parts: tuple[Part, ...]


def allowed_parts(config: Mapping[str, Any]) -> tuple[Part, ...]:
    """Read the parts that ``reel.json`` allows."""
    return build(_Allowance, {"allowed_parts": config.get("allowed_parts", [])}, "reel.json").allowed_parts


def _analyse(film: Path) -> str:
    """Return the log of the three filters for a small copy of the picture and for the sound.

    ``freezedetect`` compares the mean of whole pictures, and there the noise of a keyframe is larger than a small
    moving detail. So ``mpdecimate``, which compares blocks of 8 x 8 pixels, first drops every frame that stands still,
    ``fps`` repeats the last moving one in its place, and ``freezedetect`` only looks for equal frames. A frame moves
    when one block changes by 6 of 256 levels on average, or a third of the blocks by 3. ``freezedetect`` measures up to
    the start of a frame, so ``tpad`` repeats the last one to count the time in which it is shown.

    Blue is so dark in the luma plane that ``blackdetect`` calls a navy picture black. So it gets red, green and blue
    added together. ``silencedetect`` knows only the sound that exists, so silence fills the time before and after it.
    """
    total = "scale=flags=accurate_rnd+full_chroma_int,format=gbrp,colorchannelmixer=rg=1:rb=1,extractplanes=r"
    black = f"{total},setrange=full,blackdetect=d={MAX_BLACK_S}:pic_th=1:pix_th={BLACK_SUM / 255:.4f}"
    still = f"mpdecimate=hi={BLOCK_CHANGE}:lo={WIDE_CHANGE},fps=10,tpad=stop=1:stop_mode=clone"
    frozen = f"{still},freezedetect=n=0:d={MAX_FROZEN_S}"
    picture = f"scale={CHECK_WIDTH}:-2:flags=area,split[a][b];[a]{black},nullsink;[b]{frozen}"
    filled = f"aresample=async=1:first_pts=0,apad=whole_dur={MAX_DURATION_S}"
    sound = f"{filled},silencedetect=n={SILENCE_DB}dB:d={MAX_SILENT_S}"
    command = ["ffmpeg", "-hide_banner", "-nostats", *video_input(film), "-vf", picture]
    command += ["-af", sound, "-f", "null", "-"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-400:]}")
    return result.stderr


def _length(log: str) -> float:
    match = _LENGTH.search(log)
    if match is None:
        raise RuntimeError("ffmpeg printed no film length")
    hours, minutes, seconds = map(float, match.groups())
    return hours * 3600 + minutes * 60 + seconds


def parse_parts(log: str) -> list[Part]:
    """Read the parts to a tenth of a second.

    The log of ffmpeg 8 names a filter ``blackdetect``, that of ffmpeg 9 ``Parsed_blackdetect_7``.

    ffmpeg prints no end for a picture that is frozen until the film ends. The silence that fills up the sound goes on
    after the film, so it counts only when enough of it is in the film.
    """
    length = _length(log)
    starts: dict[str, float] = {}
    spans: list[tuple[str, float, float]] = []
    for name, edge, value in _MARK.findall("\n".join(_FILTER_LINE.findall(log))):
        if edge == "start":
            starts[name] = max(float(value), 0)
        else:
            spans.append((name, starts.pop(name), min(float(value), length)))
    spans += [(name, start, length) for name, start in starts.items()]
    parts = [
        Part(_KINDS[name], round(start, 1), round(end, 1))
        for name, start, end in spans
        if name != "silence" or length - start >= MAX_SILENT_S
    ]
    return sorted(parts, key=lambda part: part.start)


def _covered(part: Part, others: Iterable[Part]) -> bool:
    """Tell whether other parts of the same kind, taken together, cover this one."""
    reached = part.start
    for other in sorted(others, key=lambda item: item.start):
        if other.kind == part.kind and other.start <= reached + TOLERANCE_S:
            reached = max(reached, other.end)
    return part.end <= reached + TOLERANCE_S


def unexpected_parts(film: Path, allowed: Iterable[Part]) -> list[Part]:
    """Find the parts that nobody allowed. A black picture is frozen too, so it is reported only as black."""
    found = parse_parts(_analyse(film))
    known = [*allowed, *(Part(FROZEN, part.start, part.end) for part in found if part.kind == BLACK)]
    return [part for part in found if not _covered(part, known)]
