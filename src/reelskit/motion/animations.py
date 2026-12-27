"""Names of the browser animations in a film page. ``runtime/animations.js`` moves them by the film time."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

LIST_SCRIPT = "window.filmAnimations?.list() ?? {moved: [], skipped: []}"


@dataclass(frozen=True, slots=True)
class Animations:
    """``moved`` names the ``@keyframes`` of the page, ``skipped`` the properties whose CSS transition does not play."""

    moved: frozenset[str] = frozenset()
    skipped: frozenset[str] = frozenset()


type AnimationReport = Callable[[Animations], None]


def joined(parts: Iterable[Animations]) -> Animations:
    """Join what several browsers found, because each one draws only a part of the film."""
    found = tuple(parts)
    return Animations(
        frozenset(name for part in found for name in part.moved),
        frozenset(name for part in found for name in part.skipped),
    )
