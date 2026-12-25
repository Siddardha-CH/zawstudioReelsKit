"""Finds the places of a film where a person should listen again."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from reelskit.project.captions import clock
from reelskit.sound.levels import STEPS_PER_S, Hit, Levels, loud_places, silences
from reelskit.sound.loudness import TRUE_PEAK_DB
from reelskit.standards import HIT_TOLERANCE_FRAMES, HIT_WINDOW_S

ON_CHANGE_SHARE = 0.5


@dataclass(frozen=True, slots=True)
class Mark:
    """Place that needs attention. ``label`` is short, for the picture, and ``reason`` is for the list."""

    start: float
    end: float
    label: str
    reason: str

    def __str__(self) -> str:
        return f"{clock(self.start)} to {clock(self.end)}: {self.reason}"


def _hit_mark(change: float, hits: Sequence[Hit], fps: int) -> Mark | None:
    """Mark the strongest hit around a scene change, unless one at least half as strong lands on the change.

    Hits are known to one step, so a hit counts as moved only when it is more than one step above the tolerance.
    """
    strongest = max(hits, key=lambda hit: hit.strength)
    tolerance = HIT_TOLERANCE_FRAMES / fps + 1 / STEPS_PER_S
    on_change = [hit.strength for hit in hits if abs(hit.time - change) <= tolerance]
    if max(on_change, default=0) >= strongest.strength * ON_CHANGE_SHARE:
        return None
    start, end = sorted((change, strongest.time))
    distance, side = f"{end - start:.2f} s", "after" if strongest.time > change else "before"
    frames = round((end - start) * fps)
    label = f"hit {distance} {side} the change"
    return Mark(start, end, label, f"hit {distance} ({frames} frames) {side} the scene change")


def hit_marks(hits: Sequence[Hit], changes: Sequence[float], fps: int) -> list[Mark]:
    """Compare every scene change with the hits around it. A hit between two changes belongs to the nearer one."""
    near: dict[float, list[Hit]] = {}
    for hit in hits if changes else ():
        change = min(changes, key=lambda moment: abs(moment - hit.time))
        if abs(change - hit.time) <= HIT_WINDOW_S:
            near.setdefault(change, []).append(hit)
    marks = (_hit_mark(change, group, fps) for change, group in near.items())
    return [mark for mark in marks if mark is not None]


def find_marks(levels: Levels, hits: Sequence[Hit], changes: Sequence[float], fps: int) -> list[Mark]:
    """Return every place to check in the order of the film."""
    marks = hit_marks(hits, changes, fps)
    for place in silences(levels):
        length = f"{place.end - place.start:.2f} s"
        marks.append(Mark(place.start, place.end, f"silence {length}", f"silence for {length}"))
    for place in loud_places(levels):
        peak = f"peak {place.peak:+.1f} dBTP"
        marks.append(Mark(place.start, place.end, peak, f"{peak}, above the limit of {TRUE_PEAK_DB:+g} dBTP"))
    return sorted(marks, key=lambda mark: (mark.start, mark.end))
