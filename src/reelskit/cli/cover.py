from __future__ import annotations

import argparse
import tempfile
from dataclasses import replace
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.delivery import stills
from reelskit.delivery.file_type import refuse_folder
from reelskit.delivery.profiles import SIZES, Size
from reelskit.delivery.settings import Choice, engine_file, resolve
from reelskit.delivery.timing import frame_at, require_moment
from reelskit.film import spec as film
from reelskit.film.providers import require_provider
from reelskit.film.validation import validate_film
from reelskit.motion import render as motion_render
from reelskit.motion import spec as motion


def _motion_still(path: Path, second: float, picture: Path, size: Size) -> None:
    spec = motion.load_spec(path)
    require_moment(second, spec.duration)
    if problems := motion.problems(spec, Path.cwd()):
        raise ValueError("; ".join(problems))
    motion_render.still(spec, Path.cwd(), second, picture, size)


def _film_still(path: Path, second: float, picture: Path, size: Size, fps: int) -> None:
    spec = replace(film.load_spec(path), fps=fps)
    frame = frame_at(second, spec.duration_s, spec.fps)
    if problems := validate_film(spec, Path.cwd()):
        raise ValueError("; ".join(problems))
    require_provider(spec.provider).still(spec, Path.cwd(), frame, picture, size)


def _choice(path: Path, size: str | None) -> Choice:
    """A picture of a page needs no frame rate, so an open one must not start the analysis of the footage."""
    return Choice(motion.load_spec(path).fps if path.name == "motion.json" else None, size)


def _cover(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = engine_file(project)
    if path is None:
        raise FileNotFoundError(f"no motion.json or film.json in {project / 'data'}")
    out: Path = args.out or project / "out" / "cover.png"
    if args.grid:
        refuse_folder(stills.grid_file(out), stills.FORMATS)
    stills.require_format(out)
    settings = resolve(project, _choice(path, args.size))
    for problem in settings.footage_warnings:
        console.warning(problem)
    with tempfile.TemporaryDirectory(prefix="reels-cover-") as temporary:
        picture = Path(temporary) / "cover.png"
        if path.name == "motion.json":
            _motion_still(path, args.at, picture, settings.size)
        else:
            _film_still(path, args.at, picture, settings.size, settings.fps)
        console.success(f"saved the cover, {settings.size}: {stills.export(picture, out)}")
        if args.grid:
            grid = stills.export(picture, stills.grid_file(out), grid=True)
            console.success(f"saved the part visible in a 3:4 profile grid: {grid}")
    return 0


def register(commands: Commands) -> None:
    cover = commands.add_parser("cover", help="save one sharp frame as a cover image (PNG or JPEG)")
    cover.add_argument("project_dir", type=Path)
    cover.add_argument("--at", type=float, required=True, metavar="SECOND", help="moment of the film")
    cover.add_argument("--out", type=Path, help="PNG or JPEG file (default: out/cover.png)")
    cover.add_argument("--size", choices=tuple(SIZES), help="output size (default: project or recommendation)")
    cover.add_argument("--grid", action="store_true", help="also save the part that a 3:4 profile grid shows")
    cover.set_defaults(handler=_cover)
