from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def refuse_folder(out: Path, types: Iterable[str]) -> None:
    if out.is_dir():
        accepted = ", ".join(types)
        raise ValueError(f"cannot save to {out}, it is a folder: give --out a file name that ends with {accepted}")


def require_type(out: Path, file_type: str) -> None:
    """Refuse an output that a render would reject only after all its work."""
    refuse_folder(out, [file_type])
    if not out.name.lower().endswith(file_type):
        raise ValueError(f"--out must end with {file_type}, not '{out.name}'")
