"""Replaces a file that a person may have edited, and keeps the old version next to it."""

from __future__ import annotations

import re
from pathlib import Path

from reelskit.delivery.output import replacing


def back_up(path: Path) -> Path:
    """Copy the file under the next number. An older backup is never overwritten."""
    name = re.compile(rf"{re.escape(path.stem)}\.backup-(\d+){re.escape(path.suffix)}", re.IGNORECASE)
    found = filter(None, (name.fullmatch(file.name) for file in path.parent.iterdir()))
    number = max((int(match[1]) for match in found), default=0) + 1
    backup = path.with_name(f"{path.stem}.backup-{number}{path.suffix}")
    with backup.open("xb") as file:
        file.write(path.read_bytes())
    return backup


def _refusal(path: Path) -> PermissionError:
    advice = "close the program that has it open or remove its write protection"
    return PermissionError(f"cannot save {path}: {advice}")


def replace_file(path: Path, content: bytes) -> Path:
    """Replace a file in one step and return the copy of the old version."""
    try:
        with replacing(path) as unfinished:
            unfinished.write_bytes(content)
            return back_up(path)
    except PermissionError as error:
        raise _refusal(path) from error


def write_file(path: Path, content: bytes) -> Path | None:
    """Save a file that may exist already. A new file and one with the same content need no copy."""
    if path.is_file():
        return None if path.read_bytes() == content else replace_file(path, content)
    try:
        with replacing(path) as unfinished:
            unfinished.write_bytes(content)
    except PermissionError as error:
        raise _refusal(path) from error
    return None
