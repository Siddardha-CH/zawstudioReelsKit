"""Scene changes of a text film, how far they are from the beats, and new times that put them on a beat."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import count
from math import ceil

from reelskit.film.spec import FilmSpec, Scene
from reelskit.project.captions import Caption, reading_problems
from reelskit.standards import DEFAULT_FADE_S

EDGES = ("start", "end")
_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|-?\d[\d.eE+-]*')

type Edge = tuple[int, str]


@dataclass(frozen=True, slots=True)
class Change:
    """One frame in which scenes start or end. An edge is the index of the scene and ``start`` or ``end``."""

    frame: int
    edges: tuple[Edge, ...]

    def __str__(self) -> str:
        return ", ".join(f"scene {index + 1} {edge}s" for index, edge in self.edges)


@dataclass(frozen=True, slots=True)
class Move:
    """New frame of a change. ``obstacle`` says why the change stays away from its nearest beat."""

    change: Change
    frame: int
    obstacle: str = ""


def _edges(spec: FilmSpec) -> dict[Edge, int]:
    """Return the first frame with and the first frame without each scene, rounded as in a render."""
    return {
        (index, edge): ceil(round(getattr(scene, edge) * spec.fps, 6))
        for index, scene in enumerate(spec.scenes)
        for edge in EDGES
    }


def _last_frame(spec: FilmSpec) -> int:
    return round(spec.duration_s * spec.fps)


def changes(spec: FilmSpec) -> list[Change]:
    """Return the scene changes in order. The start and the end of the film are none."""
    edges = _edges(spec)
    frames = sorted({frame for frame in edges.values() if 0 < frame < _last_frame(spec)})
    return [Change(frame, tuple(sorted(edge for edge in edges if edges[edge] == frame))) for frame in frames]


def late(frame: int, beats: Sequence[float], fps: int) -> float:
    """Return how many seconds a frame comes after the nearest beat. The number is negative before the beat."""
    return min((frame / fps - beat for beat in beats), key=abs)


def _too_short(scene: Scene, seconds: float) -> bool:
    """Tell whether a scene ends before it fades in, or before people can read it by the rule for captions."""
    fades = scene.fade_s != DEFAULT_FADE_S and scene.fade_s > seconds
    return fades or bool(reading_problems([Caption(0, seconds, scene.text)]))


def _shortened(spec: FilmSpec, before: Mapping[Edge, int], after: Mapping[Edge, int]) -> list[int]:
    """Return the numbers of the scenes that lose time which they need."""
    found: list[int] = []
    for index, scene in enumerate(spec.scenes):
        old, new = (edges[index, "end"] - edges[index, "start"] for edges in (before, after))
        if new < old and _too_short(scene, new / spec.fps):
            found.append(index + 1)
    return found


def _choose(
    spec: FilmSpec, change: Change, targets: Sequence[int], edges: Mapping[Edge, int], room: range
) -> tuple[Move, dict[Edge, int]]:
    """Take the first target that keeps the order of the changes and the time to read every scene."""
    obstacles: list[str] = []
    for frame in targets:
        after = {**edges, **dict.fromkeys(change.edges, frame)}
        shortened = _shortened(spec, edges, after)
        if frame in room and not shortened:
            return Move(change, frame), after
        blocked = "another change or the edge of the film is in the way"
        obstacles.append(f"scene {shortened[0]} would be too short to read" if frame in room else blocked)
    return Move(change, change.frame, [*obstacles, "no beat within the limit"][0]), dict(edges)


def plan(spec: FilmSpec, beats: Sequence[float], limit: float) -> list[Move]:
    """Move each change to the nearest beat within ``limit`` seconds, from the first change to the last."""
    found, edges = changes(spec), _edges(spec)
    frames = [round(beat * spec.fps) for beat in beats]
    moves: list[Move] = []
    for change, end in zip(found, [*(change.frame for change in found[1:]), _last_frame(spec)], strict=True):
        away = {frame: abs(frame - change.frame) for frame in frames}
        targets = sorted((frame for frame in away if round(away[frame] / spec.fps, 6) <= limit), key=away.__getitem__)
        room = range(moves[-1].frame + 1 if moves else 1, end)
        move, edges = _choose(spec, change, targets, edges, room)
        moves.append(move)
    return moves


def second(frame: int, fps: int) -> float:
    """Return whole milliseconds that a render rounds up to exactly this frame."""
    return frame * 1000 // fps / 1000


def rewrite(text: str, moves: Sequence[Move], fps: int) -> str:
    """Return the text of ``film.json`` with the new times. Everything else in it stays as it was written."""
    order = count()

    def place(_: str) -> int:
        return next(order)

    film = json.loads(text.removeprefix("\ufeff"), parse_int=place, parse_float=place)
    numbers = [match.span() for match in _LITERAL.finditer(text) if not match[0].startswith('"')]
    times = {
        film["scenes"][index][edge]: f"{second(move.frame, fps):g}"
        for move in moves
        if move.frame != move.change.frame
        for index, edge in move.change.edges
    }
    for number in sorted(times, reverse=True):
        start, end = numbers[number]
        text = f"{text[:start]}{times[number]}{text[end:]}"
    return text
