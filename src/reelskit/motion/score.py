from __future__ import annotations

import runpy
import traceback
from pathlib import Path
from typing import Any

from reelskit.film.soundtrack import one_gain, save_sound


def run_score(file: Path, name: str) -> Any:
    """Return the sound of ``compose()``. An error in the user's file gives its line and reason, not a traceback."""
    try:
        compose = runpy.run_path(str(file)).get("compose")
        sound = compose() if callable(compose) else None
    except Exception as error:
        lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if frame.filename == str(file)]
        place = f"{name}, line {lines[-1]}" if lines else name
        raise ValueError(f"{place}: {type(error).__name__}: {error}") from error
    if not callable(compose):
        raise ValueError(f"{name} has no compose() function")
    if sound is None:
        raise ValueError(f"compose() in {name} returns nothing, end it with return and the sound")
    return sound


def level_score(score: Path, duration: float, lufs: float, out: Path) -> Path:
    """Bring a score to the target of its project with one gain. Sound after the end of the film does not count."""
    track = one_gain(score, lufs, f"atrim=duration={duration:g}")
    save_sound(["-i", str(track.file), "-af", track.filters], out)
    return out
