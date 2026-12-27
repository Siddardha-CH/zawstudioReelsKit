from __future__ import annotations

from collections.abc import Collection

from reelskit.cli import console
from reelskit.motion.animations import Animations

SHOWN_NAMES = 5


def _listed(names: Collection[str]) -> str:
    more = [f"{len(names) - SHOWN_NAMES} more"] if len(names) > SHOWN_NAMES else []
    return ", ".join([*sorted(names)[:SHOWN_NAMES], *more])


def report(found: Animations) -> None:
    """Say once for the whole film which animations of the browser were moved, and which cannot be."""
    if found.moved:
        names = _listed(found.moved)
        print(f"Note: these animations of the page follow the film time from the start of their scene: {names}.")
    if found.skipped:
        advice = "Use tween() or @keyframes instead"
        console.warning(
            f"a CSS transition does not play in a film, only its end is shown: {_listed(found.skipped)}. {advice}"
        )
