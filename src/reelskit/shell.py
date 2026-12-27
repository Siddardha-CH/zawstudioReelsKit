from __future__ import annotations

import re
from pathlib import Path

_PLAIN = re.compile(r"[\w./\\:~+-]+")


def quoted(path: Path | str) -> str:
    """Write a path as one argument of a command that a message tells the user to run."""
    text = str(path)
    return text if _PLAIN.fullmatch(text) else f'"{text}"'
