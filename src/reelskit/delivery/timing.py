from __future__ import annotations

from dataclasses import dataclass
from math import ceil


@dataclass(frozen=True, slots=True)
class Span:
    """Part of a film counted in whole frames, so that picture and sound share the same edges. ``last`` is excluded."""

    first: int
    last: int
    fps: int

    @property
    def start(self) -> float:
        return self.first / self.fps

    @property
    def duration(self) -> float:
        return (self.last - self.first) / self.fps

    @property
    def frames(self) -> range:
        return range(self.first, self.last)


def choose_span(start: float | None, end: float | None, duration: float, fps: int) -> Span:
    """Turn two moments of a film into whole frames. A missing moment means the start or the end of the film."""
    start = 0 if start is None else start
    end = duration if end is None else end
    if not 0 <= start < end <= duration:
        raise ValueError(f"cannot show {start:g} to {end:g} s, choose a range from 0 to {duration:g} s")
    span = Span(round(start * fps), round(end * fps), fps)
    if not span.frames:
        raise ValueError(f"{start:g} to {end:g} s is shorter than one frame")
    return span


def first_frame(second: float, fps: int) -> int:
    """Return the first frame at or after a moment, so that no rounding of seconds can shift it."""
    return ceil(round(second * fps, 6))


def frame_at(second: float, duration: float, fps: int) -> Span:
    """Return the single frame that is on screen at this moment."""
    require_moment(second, duration)
    frame = min(int(round(second * fps, 6)), round(duration * fps) - 1)
    return Span(frame, frame + 1, fps)


def require_moment(second: float, duration: float) -> None:
    """Refuse a moment that the film does not show. NaN is refused as well."""
    if not 0 <= second < duration:
        raise ValueError(f"{second:g} s is outside the film, choose a moment from 0 to less than {duration:g} s")
