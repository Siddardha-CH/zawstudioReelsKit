from __future__ import annotations

import argparse
import tempfile
from dataclasses import replace
from pathlib import Path

from reelskit.cli import checks, console, json_data, ratio
from reelskit.cli.arguments import Commands
from reelskit.delivery import stills
from reelskit.delivery.file_type import refuse_folder
from reelskit.delivery.profiles import SIZES
from reelskit.delivery.settings import Choice, Settings, resolve
from reelskit.delivery.timing import frame_at, require_moment
from reelskit.film import spec as film
from reelskit.film.providers import require_provider
from reelskit.motion import render as motion_render
from reelskit.motion import spec as motion
from reelskit.project.results import claim_results


def _motion_still(path: Path, second: float, picture: Path, settings: Settings) -> None:
    spec = motion.load_spec(path, settings.ratio)
    require_moment(second, spec.duration)
    checks.require_renderable(spec)
    motion_render.still(spec, Path.cwd(), second, picture, settings.size)


def _film_still(path: Path, second: float, picture: Path, settings: Settings) -> None:
    spec = replace(film.load_spec(path, settings.ratio, platform=settings.platform), fps=settings.fps)
    frame = frame_at(second, spec.duration_s, spec.fps)
    checks.require_renderable(spec)
    require_provider(spec.provider).still(spec, Path.cwd(), frame, picture, settings.size)


def draw(path: Path, second: float, picture: Path, settings: Settings) -> None:
    """Save one moment of the film as a lossless picture."""
    still = _motion_still if path.name == "motion.json" else _film_still
    still(path, second, picture, settings)


def _choice(path: Path, args: argparse.Namespace) -> Choice:
    """A picture of a page needs no frame rate, so an open one must not start the analysis of the footage."""
    fps = motion.load_spec(path).fps if path.name == "motion.json" else None
    return Choice(fps, args.size, ratio=args.ratio)


def _cover(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = checks.require_engine_file(project)
    out: Path = args.out or claim_results(project) / f"{ratio.named(project, 'cover', ratio.chosen(args))}.png"
    if args.grid:
        refuse_folder(stills.grid_file(out), stills.FORMATS)
    stills.require_format(out)
    settings = resolve(project, _choice(path, args))
    console.provide(at_s=args.at, settings=json_data.render_settings(settings))
    for problem in settings.footage_warnings:
        console.warning(problem)
    with tempfile.TemporaryDirectory(prefix="reels-cover-") as temporary:
        picture = Path(temporary) / "cover.png"
        draw(path, args.at, picture, settings)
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
    ratio.add_option(cover)
    cover.add_argument("--grid", action="store_true", help="also save the part that a 3:4 profile grid shows")
    cover.set_defaults(handler=_cover)
