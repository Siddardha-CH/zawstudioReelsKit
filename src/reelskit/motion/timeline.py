"""Start and end times by name. The film page gets the same ones from ``sequence()`` in ``runtime/timeline.js``."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from reelskit.schema import SpecError, build, read_object

TICKS_PER_SECOND = 1_000_000_000


@dataclass(frozen=True, slots=True)
class Part:
    start: float
    end: float
    duration: float


@dataclass(frozen=True, slots=True)
class Timeline:
    parts: dict[str, Part]
    end: float


@dataclass(frozen=True, slots=True)
class _Spacing:
    overlap: float = 0
    gap: float = 0


@dataclass(frozen=True, slots=True)
class _TimelineFile:
    parts: tuple[object, ...]


def _tidy(seconds: float) -> float:
    """Remove the tiny errors of added fractions. It rounds down, so that no part starts a hair after its frame."""
    return math.floor(seconds * TICKS_PER_SECOND + 0.01) / TICKS_PER_SECOND


def _number(value: object) -> float:
    """Return a finite number, or NaN for any other value, because no comparison with NaN is true."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return math.nan
    return float(value)


def _read_spacing(options: Mapping[str, object], owner: str) -> _Spacing:
    for option, value in options.items():
        if option not in ("overlap", "gap"):
            raise ValueError(
                f"unknown option {option} of {owner}: a part takes overlap and gap, the sequence also takes at"
            )
        if not _number(value) >= 0:
            raise ValueError(f"the {option} of {owner} must be a number of 0 or more")
    return _Spacing(**{option: _number(value) for option, value in options.items()})


def _read_part(part: object, number: int) -> tuple[str, float, _Spacing | None]:
    name, duration, *rest = part if isinstance(part, (list, tuple)) and len(part) in (2, 3) else ("", 0)
    if not isinstance(name, str) or not name or not all(isinstance(options, Mapping) for options in rest):
        raise ValueError(f"part {number} of the sequence must be [name, length] or [name, length, options]")
    if not _number(duration) > 0:
        raise ValueError(f"the length of {name} must be a number above 0")
    return name, _number(duration), _read_spacing(rest[0], name) if rest else None


def _check_overlap(name: str, overlap: float, duration: float, previous: float) -> None:
    if overlap and not previous:
        raise ValueError(f"{name} is the first part, so it cannot overlap another one")
    if overlap > duration:
        raise ValueError(f"the overlap of {name} is longer than the part itself")
    if overlap > previous:
        raise ValueError(f"the overlap of {name} is longer than the part before it")


def sequence(parts: Iterable[object], *, at: float = 0, overlap: float = 0, gap: float = 0) -> Timeline:
    """Place named parts such as ``("price", 0.4, {"overlap": 0.2})`` one after another.

    ``overlap`` and ``gap`` count for every part after the first one that has no options of its own.
    """
    if not math.isfinite(_number(at)):
        raise ValueError("at of the sequence must be a number")
    shared = _read_spacing({"overlap": overlap, "gap": gap}, "the sequence")
    times: dict[str, Part] = {}
    previous, end = 0.0, _tidy(at)
    for number, part in enumerate(parts, start=1):
        name, duration, own = _read_part(part, number)
        if name in times:
            raise ValueError(f"the name {name} is used twice in the sequence, give every part its own")
        spacing = own or (shared if times else _Spacing())
        _check_overlap(name, spacing.overlap, duration, previous)
        start = _tidy(end - spacing.overlap + spacing.gap)
        end = _tidy(start + duration)
        times[name] = Part(start, end, duration)
        previous = duration
    return Timeline(times, end)


def load_sequence(path: Path) -> Timeline:
    """Read the parts of ``data/timeline.json``, the file that the film page reads too."""
    file = build(_TimelineFile, read_object(path), path.name)
    try:
        return sequence(file.parts)
    except ValueError as error:
        raise SpecError([f"{path.name}: {error}"]) from None
