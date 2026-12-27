"""Puts the files next to a film that a person needs to publish it: the cover, the captions and the post text."""

from __future__ import annotations

import argparse
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from reelskit.cli import console, cover, ratio
from reelskit.cli.export_plan import Target
from reelskit.delivery.freshness import changed_input
from reelskit.delivery.output import replacing
from reelskit.delivery.platform_limits import listed
from reelskit.delivery.timing import require_moment
from reelskit.film import sheet
from reelskit.film import spec as film
from reelskit.project import captions
from reelskit.project.config import film_length
from reelskit.project.results import results_place
from reelskit.project.subtitles import subrip

CAPTIONS = "captions.srt"
POST_TEXT = "publish.md"


@dataclass(frozen=True, slots=True)
class Sources:
    """Where the files next to the films come from. ``cover`` is None when a moment of the film becomes the cover."""

    path: Path
    cover_name: str
    cover: Path | None
    cover_at: float
    captions: Path | None


def _captions_file(path: Path, spec: film.FilmSpec | None) -> Path | None:
    """Return the captions that a text film shows, or the ones next to the file of the film."""
    file = Path(spec.captions.file) if spec and spec.captions else path.with_name(captions.FILE_NAME)
    return file if file.is_file() else None


def _post_text(project: Path, platform: str) -> Path | None:
    """Return the text that belongs to one platform, or the one for all of them."""
    files = (project / f"publish.{platform}.md", project / POST_TEXT)
    return next((file for file in files if file.is_file()), None)


def _finished_cover(project: Path, name: str) -> Path | None:
    """Return the cover that ``reels cover`` saved, and warn when the film changed since then."""
    file = results_place(project) / name
    if not file.is_file():
        return None
    if changed := changed_input(project, file, Path.cwd()):
        advice = "look at it, or choose a moment with --cover-at SECOND"
        console.warning(f"the cover {file} is older than {changed}: {advice}")
    return file


def _usual_moment(spec: film.FilmSpec | None, length: float) -> float:
    """Return the middle of the film, or of a scene near it, because a text film can be empty between two scenes."""
    return sheet.review_frames(spec, 1)[0] / spec.fps if spec else length / 2


def _cover_moment(args: argparse.Namespace, spec: film.FilmSpec | None, finished: Path | None) -> float:
    length: float = film_length(args.project_dir) or 0
    if args.cover_at is not None:
        require_moment(args.cover_at, length)
        return float(args.cover_at)
    moment = _usual_moment(spec, length)
    if finished is None:
        console.show(f"Note: the cover shows the film at {moment:.1f} s, choose another moment with --cover-at SECOND.")
    return moment


def find(args: argparse.Namespace, path: Path, found: Sequence[Target]) -> Sources:
    """Look for the files before the first render, and tell which ones the project does not have."""
    project, settings = args.project_dir, found[0].settings
    text_film = path.name == "film.json"
    spec = replace(film.load_spec(path, settings.ratio), fps=settings.fps) if text_film else None
    name = f"{ratio.named(project, 'cover', settings.ratio)}.png"
    finished = _finished_cover(project, name) if args.cover_at is None else None
    moment = _cover_moment(args, spec, finished)
    spoken = _captions_file(path, spec)
    if spoken is None:
        console.show(f"Note: the project has no captions, so there is no {CAPTIONS}.")
    if without := [target.name for target in found if _post_text(project, target.name) is None]:
        console.show(f"Note: no post text for {listed(tuple(without), 'and')}: write it to {project / POST_TEXT}.")
    return Sources(path, name, finished, moment, spoken)


def _draw_cover(sources: Sources, target: Target, folder: Path) -> Path:
    """Draw the moment of the film. Films with the same frames and size share the drawing in ``folder``."""
    drawn = folder / f"{target.settings.size.name}.png"
    if not drawn.exists():
        cover.draw(sources.path, sources.cover_at, drawn, target.settings)
    return drawn


def save_cover(sources: Sources, target: Target, folder: Path) -> Path:
    out = target.folder / sources.cover_name
    picture = sources.cover or _draw_cover(sources, target, folder)
    with replacing(out) as unfinished:
        shutil.copyfile(picture, unfinished)
    return out


def _name_leftover(out: Path) -> None:
    if out.exists():
        console.warning(f"an earlier export saved {out}, and the project has no such text any more. Delete it")


def save_captions(sources: Sources, target: Target) -> Path | None:
    out = target.folder / CAPTIONS
    if sources.captions is None:
        _name_leftover(out)
        return None
    with replacing(out) as unfinished:
        unfinished.write_text(subrip(captions.load(sources.captions)), encoding="utf-8", newline="\n")
    return out


def save_post_text(project: Path, target: Target) -> Path | None:
    source, out = _post_text(project, target.name), target.folder / POST_TEXT
    if source is None:
        _name_leftover(out)
        return None
    with replacing(out) as unfinished:
        shutil.copyfile(source, unfinished)
    return out
