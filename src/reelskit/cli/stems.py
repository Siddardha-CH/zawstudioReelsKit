"""The ``--stems`` option of ``reels render``: the sounds of a film in files of their own."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from reelskit.cli import console
from reelskit.delivery.output import require_unused
from reelskit.film import stems
from reelskit.film.clips import CLIP
from reelskit.film.soundtrack import SoundReport
from reelskit.film.spec import EFFECT, MUSIC, VOICE

HELP = "also save the voice, music and effects as WAV files, and the film without its music"
CONTENTS = {
    VOICE: "voice",
    MUSIC: "music",
    EFFECT: "effects",
    CLIP: "sound of the clips",
    stems.FILM_WITHOUT_MUSIC: "film without music",
}


@contextmanager
def saving(
    args: argparse.Namespace, film: Path, name: Path, duration: float, used: Iterable[Path] = ()
) -> Iterator[SoundReport | None]:
    """Yield what a render does with the sound of the film. ``name`` is the film that gives the files their names."""
    if not args.stems:
        yield None
        return
    files, recordings = stems.stem_files(name), list(used)
    for file in files.values():
        require_unused(file, recordings)
    with stems.saving(film, files, duration) as found:
        yield found.save
    for content, file in files.items():
        if content in found.saved:
            console.success(f"saved the {CONTENTS[content]}: {file}")
        elif file.exists():
            console.warning(f"{file} is from an earlier render, so it does not belong to the new film. Delete it")
