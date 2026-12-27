from __future__ import annotations

import contextlib
import inspect
import runpy
import traceback
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelskit.film.soundtrack import one_gain, save_sound
from reelskit.sound.cues import Cue


@contextlib.contextmanager
def _explained(file: Path, name: str) -> Iterator[None]:
    """Give the line and the reason of an error in the user's file, not a traceback."""
    try:
        yield
    except (Exception, SystemExit) as error:
        lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if frame.filename == str(file)]
        place = f"{name}, line {lines[-1]}" if lines else name
        reason = "a score cannot end the render, remove exit()" if isinstance(error, SystemExit) else error
        raise ValueError(f"{place}: {type(error).__name__}: {reason}") from error


@dataclass(frozen=True, slots=True)
class Score:
    """The Python file with the sound of a film. ``name`` is its path for messages."""

    file: Path
    name: str
    compose: Callable[..., Any]

    @property
    def takes_cues(self) -> bool:
        return "cues" in inspect.signature(self.compose).parameters

    def sound(self, cues: Sequence[Cue] = ()) -> Any:
        """Return the sound of ``compose()``. Only a function with a ``cues`` parameter gets the cues of the page."""
        with _explained(self.file, self.name):
            sound = self.compose(cues=tuple(cues)) if self.takes_cues else self.compose()
        if sound is None:
            raise ValueError(f"compose() in {self.name} returns nothing, end it with return and the sound")
        return sound


def load_score(file: Path, name: str) -> Score:
    with _explained(file, name):
        compose = runpy.run_path(str(file)).get("compose")
    if not callable(compose):
        raise ValueError(f"{name} has no compose() function")
    return Score(file, name, compose)


def level_score(score: Path, duration: float, lufs: float, out: Path) -> Path:
    """Bring a score to the target of its project with one gain. Sound after the end of the film does not count."""
    track = one_gain(score, lufs, f"atrim=duration={duration:g}")
    save_sound(["-i", str(track.file), "-af", track.filters], out)
    return out
