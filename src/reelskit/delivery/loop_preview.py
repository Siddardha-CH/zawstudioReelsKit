"""The file in which `reels loop` saves the join of a film."""

from __future__ import annotations

from pathlib import Path

from reelskit.shell import quoted

ENDING = ".loop.mp4"
MARK = "preview of a join, saved by reels loop"
HEAD_BYTES = 1 << 20


def is_loop_preview(file: Path) -> bool:
    """Tell a preview from somebody's own film with such a name. A preview has its metadata at the start of the file."""
    if not file.name.lower().endswith(ENDING):
        return False
    try:
        with file.open("rb") as content:
            return MARK.encode() in content.read(HEAD_BYTES)
    except OSError:
        return False


def loop_preview_file(film: Path) -> Path:
    """Name the preview after its film. Only an MP4 film loses its ending, so x.mov and x.mp4 have a preview each."""
    file = film.with_name(f"{film.stem if film.suffix == '.mp4' else film.name}{ENDING}")
    if file.exists() and not is_loop_preview(file):
        raise FileExistsError(
            f"{file} is not a preview from `reels loop`, so it is not replaced. "
            f"Rename it, or choose another file for the preview: reels loop {quoted(film)} --out <file>.mp4"
        )
    return file
