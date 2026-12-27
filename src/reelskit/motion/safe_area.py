"""Finds text of an animated film that stays outside the safe area. ``text_boxes.js`` reads the boxes from the page."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path

from reelskit.delivery.profiles import PLATFORMS, Platform, Ratio
from reelskit.motion.camera import Camera
from reelskit.motion.spec import MotionSpec
from reelskit.standards import (
    OUTSIDE_LIMIT_S,
    OUTSIDE_STEP_S,
    OUTSIDE_TOLERANCE,
    SAFE_MARGIN,
    VISIBLE_OPACITY,
)

MAX_MESSAGES = 10
MAX_QUOTE = 40
WINDOW = round(OUTSIDE_LIMIT_S / OUTSIDE_STEP_S)
SCRIPT = Path(__file__).with_name("text_boxes.js")


@dataclass(frozen=True, slots=True)
class TextBox:
    """Painted box of one text in layout pixels. ``element`` is the place of its HTML element in the page."""

    element: str
    text: str
    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True, slots=True)
class Moment:
    """Visible texts at one time. ``unread`` means that the page also has a part that the script cannot read."""

    time: float
    boxes: tuple[TextBox, ...]
    unread: bool = False


@dataclass(frozen=True, slots=True)
class Edge:
    """Edge of a text that is the farthest outside at one moment. A negative distance means inside."""

    distance: float
    side: str = ""
    position: float = 0
    limit: int = 0
    time: float = 0
    text: str = ""

    def __str__(self) -> str:
        edge = f"its {self.side} edge is at {self.position:.0f} px, the limit is {self.limit} px"
        return f"{_quote(self.text)} leaves the safe area by {self.distance:.0f} px at {self.time:g} s: {edge}"


def _quote(text: str) -> str:
    return f'"{text}"' if len(text) <= MAX_QUOTE else f'"{text[:MAX_QUOTE].rstrip()}..."'


_ABSENT = Edge(-math.inf)
_distance = attrgetter("distance")


def look(spec: MotionSpec, camera: Camera) -> list[Moment]:
    """Read the boxes of all visible texts at moments that are close enough to notice every longer stay outside.

    Drawing a heavy page takes long, so only one moment per time limit is always read. Every longer stay meets one of
    them. The steps before and after it are read for as long as the same text stays outside. The rest stays empty.
    """
    script = SCRIPT.read_text(encoding="utf-8")
    times = [round(index * OUTSIDE_STEP_S, 3) for index in range(math.ceil(spec.duration / OUTSIDE_STEP_S))]
    seen: dict[int, Moment] = {}

    def outside(index: int) -> set[str]:
        if index not in seen:
            answer = camera.ask(times[index], script, VISIBLE_OPACITY)
            seen[index] = Moment(times[index], tuple(TextBox(**box) for box in answer["boxes"]), answer["unread"])
        return _outside(seen[index], spec.ratio)

    for start in range(0, len(times), WINDOW):
        before = range(start - 1, max(start - WINDOW, -1), -1)
        after = range(start + 1, min(start + WINDOW, len(times)))
        for steps in (before, after):
            staying = outside(start)
            for index in steps:
                if not staying:
                    break
                staying &= outside(index)
    return [seen.get(index, Moment(time, ())) for index, time in enumerate(times)]


def _outside(moment: Moment, ratio: Ratio) -> set[str]:
    """Return the elements that are outside the safe area of at least one platform."""
    edges = ((box.element, _worst_edge(box, moment.time, PLATFORMS["all"], ratio)) for box in moment.boxes)
    return {element for element, edge in edges if edge.distance > OUTSIDE_TOLERANCE}


def _worst_edge(box: TextBox, time: float, platform: Platform, ratio: Ratio) -> Edge:
    zones = platform.zones_for(ratio)
    right, bottom = ratio.width - SAFE_MARGIN, ratio.height - zones.bottom
    edges = (
        Edge(SAFE_MARGIN - box.left, "left", box.left, SAFE_MARGIN, time, box.text),
        Edge(box.right - right, "right", box.right, right, time, box.text),
        Edge(zones.top - box.top, "top", box.top, zones.top, time, box.text),
        Edge(box.bottom - bottom, "bottom", box.bottom, bottom, time, box.text),
    )
    return max(edges, key=_distance)


def _lasting(edges: Sequence[Edge]) -> list[Edge]:
    """Return the farthest edge that each text of an element keeps for the whole time limit.

    A text that flies through the margin is far outside, but only for a moment, so it does not count. A text that
    changes faster than the limit, such as a counter, gives one edge for all its values.
    """
    steady: dict[str, Edge] = {}
    changing: list[Edge] = []
    for start in range(len(edges) - WINDOW + 1):
        window = edges[start : start + WINDOW]
        edge = min(window, key=_distance)
        if edge.distance <= OUTSIDE_TOLERANCE:
            continue
        if any(other.text != edge.text for other in window):
            changing.append(edge)
        else:
            steady[edge.text] = max(steady.get(edge.text, edge), edge, key=_distance)
    return list(steady.values()) or ([max(changing, key=_distance)] if changing else [])


def texts_outside(moments: Sequence[Moment], platform: Platform, ratio: Ratio) -> list[Edge]:
    """Return the worst edge of each text that stays outside the margins or under the interface of the platform."""
    tracks: dict[str, list[Edge]] = {}
    for index, moment in enumerate(moments):
        for box in moment.boxes:
            track = tracks.setdefault(box.element, [_ABSENT] * len(moments))
            track[index] = _worst_edge(box, moment.time, platform, ratio)
    found = [edge for track in tracks.values() for edge in _lasting(track)]
    return sorted(found, key=attrgetter("time"))


def problems(edges: Sequence[Edge]) -> list[str]:
    """Return one message for each text, and one for all that are too many to name."""
    return _shortened([str(edge) for edge in edges], "texts leave the safe area")


def lost_texts(first: Sequence[Moment], other: Sequence[Moment], names: tuple[str, str]) -> list[str]:
    """Return the texts that only the first shape of a film shows. Text fully outside the frame has no box to measure.

    Only the moments that are read in every shape are compared, see ``look``.
    """
    seen = {box.text for moment in other for box in moment.boxes}
    texts = dict.fromkeys(box.text for moment in first[::WINDOW] for box in moment.boxes if box.text not in seen)
    messages = [f"{_quote(text)} is in the picture in {names[0]} but not in {names[1]}" for text in texts]
    return _shortened(messages, f"texts are not in the picture in {names[1]}")


def _shortened(messages: list[str], rest: str) -> list[str]:
    more = len(messages) - MAX_MESSAGES
    return [*messages[:MAX_MESSAGES], f"{more} more {rest}"] if more > 0 else messages
