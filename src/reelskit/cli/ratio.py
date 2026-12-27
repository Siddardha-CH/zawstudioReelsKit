"""The shapes that a command works with, and the names of the files that belong to them."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator
from pathlib import Path

from reelskit.delivery.profiles import RATIOS, Ratio
from reelskit.delivery.settings import own_ratio, read_json, target_ratio
from reelskit.project.results import results_folder
from reelskit.schema import SpecError

ALL = "all"
HELP = "shape of the film (default: format in reel.json)"

type Found = dict[Ratio, list[str]]


def add_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ratio", choices=tuple(RATIOS), help=HELP)


def _config(project: Path) -> dict[str, object]:
    """Read ``reel.json``. A damaged file counts as empty here, because every command reports it itself."""
    try:
        return read_json(project / "data" / "reel.json")
    except SpecError:
        return {}


def chosen(args: argparse.Namespace) -> Ratio:
    """Return the shape from ``--ratio``, or the one that the project has without it."""
    return target_ratio(_config(args.project_dir), args.ratio)


def is_other(project: Path, ratio: Ratio) -> bool:
    return ratio != own_ratio(_config(project))


def named(project: Path, name: str, ratio: Ratio) -> str:
    """Add another shape to the name of a file, so that it never replaces the film in the own shape."""
    return f"{name}.{ratio.file_part}" if is_other(project, ratio) else name


def as_option(project: Path, ratio: Ratio) -> str:
    """Return the end of a command in an advice, so that it works with the same shape."""
    return f" --ratio {ratio.name}" if is_other(project, ratio) else ""


def finished_films(project: Path, name: str) -> Iterator[Path]:
    """Yield the rendered film of every shape that exists."""
    folder = results_folder(project)
    films = (folder / f"{named(project, name, ratio)}.mp4" for ratio in RATIOS.values())
    yield from (film for film in films if film.is_file())


def to_check(args: argparse.Namespace) -> list[Ratio]:
    """Return the shapes that a check looks at, the own one of the project first."""
    if args.ratio != ALL:
        return [chosen(args)]
    own = own_ratio(_config(args.project_dir))
    return [own, *(ratio for ratio in RATIOS.values() if ratio != own)]


def find_in(ratios: list[Ratio], find: Callable[[Ratio], list[str]]) -> Found:
    """Collect the messages of every shape. What the first one already says is not repeated for the others."""
    first, *others = ratios
    found = {first: find(first)}
    return found | {ratio: [message for message in find(ratio) if message not in found[first]] for ratio in others}


def messages(found: Found) -> list[str]:
    """Return all messages. The ones that only another shape has start with its name."""
    first, *others = found
    return found[first] + [f"{ratio.name}: {message}" for ratio in others for message in found[ratio]]
