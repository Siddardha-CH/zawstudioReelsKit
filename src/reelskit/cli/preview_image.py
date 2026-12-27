from __future__ import annotations

import argparse
import math
from collections.abc import Callable
from dataclasses import replace
from fractions import Fraction
from functools import partial
from pathlib import Path

from reelskit.cli import checks, console, params, ratio
from reelskit.cli.arguments import Commands, positive
from reelskit.defaults import choose
from reelskit.delivery.footage import UnusableClipError, probe
from reelskit.delivery.freshness import changed_input
from reelskit.delivery.output import replacing
from reelskit.delivery.preview_image import (
    FORMATS,
    Request,
    Result,
    Source,
    choose_part,
    find_encoder,
    plan,
    rate_name,
    require_ending,
    save,
)
from reelskit.delivery.profiles import SIZES, Ratio
from reelskit.delivery.settings import Choice, resolve
from reelskit.film import spec as film
from reelskit.film.providers import require_provider
from reelskit.motion import render as motion_render
from reelskit.motion import spec as motion
from reelskit.project.params import Given
from reelskit.project.results import claim_results, finished_film
from reelskit.standards import PREVIEW_IMAGE_MB, PREVIEW_IMAGE_S
from reelskit.work_folder import work_folder

type Spec = motion.MotionSpec | film.FilmSpec


def _above_zero(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = 0
    if not 0 < value < math.inf:
        raise argparse.ArgumentTypeError(f"must be a number above 0, not '{text}'")
    return value


def _rate(text: str) -> Fraction:
    return Fraction(str(_above_zero(text)))


def _load(path: Path, shape: Ratio, given: Given) -> Spec:
    if path.name == "motion.json":
        return motion.load_spec(path, shape, given)
    return film.load_spec(path, shape, given)


def _length(spec: Spec) -> float:
    return spec.duration_s if isinstance(spec, film.FilmSpec) else spec.duration


def _finished(args: argparse.Namespace, path: Path, file: Path) -> Source:
    try:
        clip = probe(file)
    except UnusableClipError as error:
        raise RuntimeError(f"cannot read {file}: {error}. Render the film again with `reels render`") from error
    fps = Fraction(clip.fps).limit_denominator(1001)
    length = _length(_load(path, ratio.chosen(args), params.given(args)))
    span = choose_part(args.start, args.end, min(length, clip.duration), round(fps))
    return Source(file, clip.width, clip.height, fps, span, span.start)


def _draft_size(width: int | None, shape: Ratio) -> str:
    """Return the smallest size that has the wanted width."""
    return next((size.name for size in SIZES.values() if size.shaped(shape).width >= (width or 0)), "4k")


def _draft(args: argparse.Namespace, path: Path, file: Path) -> tuple[Source, Callable[[], Path]]:
    """Describe a draft of the wanted part, and return the job that renders it."""
    shape = ratio.chosen(args)
    settings = resolve(args.project_dir, Choice(None, _draft_size(args.width, shape), "draft", shape.name))
    for problem in settings.footage_warnings:
        console.warning(problem)
    spec, root, size, quality = _load(path, shape, params.given(args)), Path.cwd(), settings.size, settings.quality
    checks.require_renderable(spec)
    span = choose_part(args.start, args.end, _length(spec), settings.fps)
    source = Source(file, size.width, size.height, Fraction(settings.fps), span, 0)
    if isinstance(spec, film.FilmSpec):
        spec = replace(spec, fps=settings.fps)
        provider = require_provider(spec.provider)
        return source, partial(provider.render, spec, root, file, size, quality, span)
    silent = replace(spec, fps=settings.fps, samples=1, score=None)
    workers = choose("workers").value
    job = partial(motion_render.render, silent, root, file, size=size, quality=quality, workers=workers, span=span)
    return source, job


def _draft_reason(project: Path, file: Path) -> str | None:
    """Say why the finished film cannot be used. None means that it can."""
    if not file.is_file():
        return f"the finished film {file} does not exist"
    changed = changed_input(project, file, Path.cwd())
    return f"{changed} changed after {file} was rendered" if changed else None


def _describe(source: Source, reason: str | None) -> str:
    part = f"{source.part.start:g} to {source.part.start + source.part.duration:g} s"
    if reason is not None:
        return f"Source: a new draft of {part}, because {reason}"
    unchecked = "Not checked: files outside the project that none of its files names in full"
    return f"Source: {part} of {source.file}\n{unchecked}. After a change there run `reels render` first."


def _result_values(request: Request, source: Source, result: Result) -> dict[str, object]:
    recipe = result.recipe
    return {
        "file_size_mb": result.size / 1e6,
        "max_file_size_mb": request.limit / 1e6,
        "width": recipe.width,
        "height": source.picture_height(recipe.width),
        "fps": float(recipe.fps),
        "detail": recipe.detail.name,
    }


def _describe_result(request: Request, source: Source, result: Result) -> str:
    recipe = result.recipe
    picture = f"{recipe.width} x {source.picture_height(recipe.width)} px, {rate_name(recipe.fps)} fps"
    return f"{result.size / 1e6:.2f} MB (limit {request.limit / 1e6:g} MB), {picture}, {recipe.detail.name}"


def _preview_image(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = checks.require_engine_file(project)
    kind, usual = FORMATS[args.format], finished_film(project)
    name = params.named(ratio.named(project, usual.stem, ratio.chosen(args)), params.choose(args, path))
    full = usual.with_name(f"{name}.mp4")
    out: Path = args.out or claim_results(project) / f"{name}.preview{kind.endings[0]}"
    require_ending(kind, out)
    encoder = find_encoder(kind)
    request = Request(kind, args.max_mb * 1e6, args.width, args.fps)
    reason = _draft_reason(project, full)
    with work_folder("reels-preview-") as folder:
        if reason is None:
            source, render = _finished(args, path, full), None
        else:
            source, render = _draft(args, path, folder / "draft.mp4")
        recipes = plan(request, source)
        console.show(_describe(source, reason))
        end = source.part.start + source.part.duration
        console.provide(part={"from_s": source.part.start, "to_s": end}, draft_reason=reason)
        with replacing(out) as target:
            if render is not None:
                render()
            result = save(request, source, recipes, encoder, target)
    console.success(f"saved the preview image, {_describe_result(request, source, result)}: {out}")
    reductions = result.recipe.reductions(recipes[0])
    console.show(f"Reduced to fit the limit: {', '.join(reductions) or 'nothing'}.", reductions=reductions)
    console.provide(**_result_values(request, source, result))
    return 0


def register(commands: Commands) -> None:
    preview = commands.add_parser("preview-image", help="save a short looped GIF, WebP or APNG below a size limit")
    preview.add_argument("project_dir", type=Path)
    preview.add_argument("--from", dest="start", type=float, metavar="SECOND", help="first moment (default: 0)")
    preview.add_argument(
        "--to", dest="end", type=float, metavar="SECOND", help=f"last moment (default: {PREVIEW_IMAGE_S} s later)"
    )
    preview.add_argument("--format", choices=tuple(FORMATS), default="gif", help="file format (default: gif)")
    ratio.add_option(preview)
    preview.add_argument("--width", type=positive, metavar="PIXELS", help="keep this width")
    preview.add_argument("--fps", type=_rate, help="keep this frame rate")
    preview.add_argument(
        "--max-mb", type=_above_zero, default=PREVIEW_IMAGE_MB, help=f"size limit (default: {PREVIEW_IMAGE_MB})"
    )
    preview.add_argument("--out", type=Path, help="output file (default: out/<name>.preview with the ending)")
    params.add_options(preview)
    preview.set_defaults(handler=_preview_image)
