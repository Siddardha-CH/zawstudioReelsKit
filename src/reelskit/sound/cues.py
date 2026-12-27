"""Sounds that a film page asks for with ``cue()``. This module needs no extra package, ``effects`` plays them."""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Cue:
    """A sound by its name and its second of the film. ``strength`` is above 0 and at most 1, the full volume."""

    at: float
    sound: str
    strength: float = 1


class CueWarning(UserWarning):
    """A cue that nobody will hear. The film is made without it."""


def warn(message: str) -> None:
    warnings.warn(message, CueWarning, stacklevel=2)


def moments(cues: Sequence[Cue]) -> str:
    return ", ".join(f"{round(cue.at, 3):g} s" for cue in cues)


def warn_about_late(cues: Sequence[Cue], duration: float) -> None:
    for cue in cues:
        if cue.at >= duration:
            warn(f"the cue '{cue.sound}' at {moments([cue])} comes after the end of the film ({duration:g} s)")
