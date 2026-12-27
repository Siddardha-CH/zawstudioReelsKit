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


def list_mark(cuts: Iterable[Cut]) -> str:
    """Return the text that a clip keeps about its list: a hash of all that changes the clip, so without the notes.

    A clip can be published, so the text does not name the recordings.
    """
    parts = [(safe_relative_path(cut.file).as_posix(), *map(float, (cut.from_, cut.to, cut.speed))) for cut in cuts]
    return f"{PREFIX}{hashlib.sha256(json.dumps(parts).encode()).hexdigest()}"


def _is_older(clip: Path, cuts: Iterable[Cut]) -> bool:
    """Compare the marks. A video of somebody else and a clip without a mark have nothing to compare."""
    tags = file_tags(clip)
    made_from = tags.get("description", "")
    return tags.get("comment") == MARK and made_from.startswith(PREFIX) and made_from != list_mark(cuts)


def notes(project_dir: Path) -> list[str]:
    """Say that the clip was made from another list. A list with mistakes is left to `reels check`."""
    clip = clip_of(project_dir)
    if not clip.is_file() or not path_of(project_dir).is_file() or shutil.which("ffprobe") is None:
        return []
    try:
        older = _is_older(clip, load(project_dir))
    except OSError, ValueError:
        return []
    folder = project_dir.as_posix()
    command = f"reels cut {f'"{folder}"' if ' ' in folder else folder}"
    return [f"{clip.name} was made from an older {FILE_NAME}: run `{command}`"] if older else []
