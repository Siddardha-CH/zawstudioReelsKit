from __future__ import annotations

import runpy
import traceback
from pathlib import Path
from typing import Any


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
