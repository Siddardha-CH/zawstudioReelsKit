from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from reelskit.cli import checks, console, json_data, params, ratio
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
from reelskit.project.params import NOTHING, Given
from reelskit.project.results import claim_results
from reelskit.work_folder import work_folder


def _motion_still(spec: motion.MotionSpec, second: float, picture: Path, settings: Settings) -> None:
    require_moment(second, spec.duration)
    checks.require_renderable(spec)
    motion_render.still(spec, Path.cwd(), second, picture, settings.size)


def _film_still(spec: film.FilmSpec, second: float, picture: Path, settings: Settings) -> None:
    frame = frame_at(second, spec.duration_s, spec.fps)
    checks.require_renderable(spec)
    require_provider(spec.provider).still(spec, Path.cwd(), frame, picture, settings.size)


def draw(path: Path, second: float, picture: Path, settings: Settings, given: Given = NOTHING) -> None:
    """Save one moment of the film as a lossless picture."""
    if path.name == "motion.json":
        _motion_still(motion.load_spec(path, settings.ratio, given), second, picture, settings)
        return
    spec = film.load_spec(path, settings.ratio, given, platform=settings.platform)
    _film_still(replace(spec, fps=settings.fps), second, picture, settings)


def _choice(path: Path, args: argparse.Namespace) -> Choice:
    """A picture of a page needs no frame rate, so an open one must not start the analysis of the footage."""
    fps = motion.load_spec(path).fps if path.name == "motion.json" else None
    return Choice(fps, args.size, ratio=args.ratio)


def _cover(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = checks.require_engine_file(project)
    name = params.named(ratio.named(project, "cover", ratio.chosen(args)), params.choose(args, path))
    out: Path = args.out or claim_results(project) / f"{name}.png"
    if args.grid:
        refuse_folder(stills.grid_file(out), stills.FORMATS)
    stills.require_format(out)
    settings = resolve(project, _choice(path, args))
    console.provide(at_s=args.at, settings=json_data.render_settings(settings))
    for problem in settings.footage_warnings:
        console.warning(problem)
    with work_folder("reels-cover-") as folder:
        picture = folder / "cover.png"
        draw(path, args.at, picture, settings, params.given(args))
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
    params.add_options(cover)
    cover.set_defaults(handler=_cover)
