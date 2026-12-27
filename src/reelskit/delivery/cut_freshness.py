"""Tells whether the clip of a cut list shows the list as it is now."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterable
from pathlib import Path

from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.recording import file_tags
from reelskit.project.assets import safe_relative_path
from reelskit.project.cut_list import FILE_NAME, Cut, clip_of, load, path_of

PREFIX = "cut list "
ZOOMED = " with zoom"


def list_mark(cuts: Iterable[Cut], zoom: bool = False) -> str:
    """Return the text that a clip keeps about its list: a hash of all that changes the clip, so without the notes.

    A clip can be published, so the text does not name the recordings.
    """
    parts = [(safe_relative_path(cut.file).as_posix(), *map(float, (cut.from_, cut.to, cut.speed))) for cut in cuts]
    return f"{PREFIX}{hashlib.sha256(json.dumps(parts).encode()).hexdigest()}{ZOOMED if zoom else ''}"


def _older_mark(clip: Path, cuts: Iterable[Cut]) -> str:
    """Return the mark of another list. A video of somebody else and a clip without a mark have nothing to compare."""
    tags = file_tags(clip)
    made_from = tags.get("description", "")
    is_known = tags.get("comment") == MARK and made_from.startswith(PREFIX)
    return made_from if is_known and made_from.removesuffix(ZOOMED) != list_mark(cuts) else ""


def notes(project_dir: Path) -> list[str]:
    """Say that the clip was made from another list. A list with mistakes is left to `reels check`."""
    clip = clip_of(project_dir)
    if not clip.is_file() or not path_of(project_dir).is_file() or shutil.which("ffprobe") is None:
        return []
    try:
        older = _older_mark(clip, load(project_dir))
    except OSError, ValueError:
        return []
    folder = project_dir.as_posix()
    command = (
        f"reels cut {f'"{folder}"' if ' ' in folder else folder}{' --zoom-cuts' if older.endswith(ZOOMED) else ''}"
    )
    return [f"{clip.name} was made from an older {FILE_NAME}: run `{command}`"] if older else []
