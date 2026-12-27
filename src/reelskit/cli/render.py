from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path

from reelskit import progress
from reelskit.cli import animations, checks, console, json_data, params, platforms, ratio, safe_area, stems, versions
from reelskit.cli.arguments import Commands, positive
from reelskit.cli.loop import check_after_render
from reelskit.cli.loudness import (
    explain_quiet,
    measure_or_explain,
    print_loudness,
    print_report,
    target_of,
    warn_about_peak,
)
from reelskit.defaults import SETTINGS, choose
from reelskit.delivery import cut_freshness
from reelskit.delivery.file_type import require_type
from reelskit.delivery.output import require_unused
from reelskit.delivery.picture_check import FROZEN, Part, unexpected_parts
from reelskit.delivery.platform_limits import film_conflicts
from reelskit.delivery.profiles import QUALITIES, SIZES, Platform
from reelskit.delivery.settings import Choice, Settings, read_json, resolve, target_platform
from reelskit.delivery.timing import Span, choose_span, frame_at, require_moment
from reelskit.film import sheet
from reelskit.film import spec as film
from reelskit.film.clip_voice import loud_clips
from reelskit.film.clips import read_parts, steadied
from reelskit.film.providers import PROVIDERS, require_provider
from reelskit.film.soundtrack import has_sound
from reelskit.film.stabilize import Plan, strength
from reelskit.film.tracks import voice_over_music
from reelskit.integrations.events import Event, EventLog
from reelskit.motion import render as motion_render
from reelskit.motion import spec as motion
from reelskit.project import workspace
from reelskit.project.config import film_length, length_notes
from reelskit.project.loudness_target import after_volume, loudness_target, with_target
from reelskit.project.params import Chosen, Given
from reelskit.project.results import claim_results, project_name, results_place
from reelskit.project.scaffold import path_from_run_folder
from reelskit.sound.target import LoudnessTarget
from reelskit.standards import FRAME_RATES, MIN_VOICE_OVER_MUSIC_DB, TARGET_LUFS

REVIEW_FRAMES = 24

type SheetDrawer = Callable[..., Path]

FAILURE_REASONS: tuple[tuple[type[BaseException], str], ...] = (
    (KeyboardInterrupt, "stopped by the user"),
    (FileNotFoundError, "missing file"),
    (PermissionError, "no access to a file"),
    (OSError, "file error"),
    (ValueError, "invalid film"),
    (RuntimeError, "engine error"),
)


def _report_loudness(file: Path, target: LoudnessTarget) -> tuple[int, float | None]:
    sound = measure_or_explain(file, target)
    if sound is None:
        return 1, None
    code = print_loudness(sound.integrated, target)
    warn_about_peak(sound, target)
    explain_quiet(sound, target)
    return code, sound.integrated


def report_file_size(file: Path, platform: Platform) -> int:
    megabytes = file.stat().st_size / 1e6
    console.provide(file_size_mb=megabytes, max_file_size_mb=platform.max_megabytes)
    ok = platform.max_megabytes is None or megabytes <= platform.max_megabytes
    limit = "no stated limit" if platform.max_megabytes is None else f"limit {platform.max_megabytes} MB"
    print(console.status(ok, f"file size {megabytes:.1f} MB ({platform.name}: {limit})"))
    return 0 if ok else 1


def _planned_stills(path: Path, settings: Settings, given: Given) -> list[Part]:
    """Return the scenes of ``film.json`` without a clip. Their text stands still by design."""
    if path.name == "motion.json":
        return []
    scenes = film.load_spec(path, settings.ratio, given, platform=settings.platform).scenes
    return [Part(FROZEN, scene.start, scene.end) for scene in scenes if scene.clip is None]


def _warn_about_parts(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> None:
    """Name black, frozen and silent parts. They never change the exit code, because they can be there on purpose."""
    if args.skip_picture_check:
        return
    try:
        found = unexpected_parts(out, (*settings.allowed_parts, *_planned_stills(path, settings, params.given(args))))
    except (OSError, RuntimeError, ValueError) as error:
        console.warning(f"the film was not checked for black, frozen and silent parts: {error}")
        return
    console.provide(unexpected_parts=found)
    if not found:
        console.success("no unexpected black, frozen or silent parts")
        return
    for part in found:
        console.warning(str(part))
    example = json.dumps({"allowed_parts": [asdict(found[0])]})
    print(f"Note: look at each of these parts in the film. To keep one, allow it in data/reel.json: {example}")


def _failure_reason(error: BaseException) -> str:
    """Name the kind of failure. The message itself can hold file paths, so it never reaches the log."""
    return next((reason for kind, reason in FAILURE_REASONS if isinstance(error, kind)), "unexpected error")


def _logged(
    args: argparse.Namespace, provider: str, settings: Settings, span: Span | None, job: Callable[[], Path]
) -> Path:
    """Run a render and record how it started and ended."""
    project = project_name(args.project_dir)
    details: dict[str, str | int | float | bool] = {
        "folder": path_from_run_folder(args.project_dir),
        "provider": provider,
        "fps": settings.fps,
        "size": settings.size.name,
        "quality": settings.quality.name,
    }
    if ratio.is_other(args.project_dir, settings.ratio):
        details["ratio"] = settings.ratio.name
    if args.chosen.changed:
        details["with_values"] = True
    if span is not None:
        details |= {"preview": True, "from": span.start, "to": span.start + span.duration}
    console.provide(engine=provider, preview=span and {"from_s": details["from"], "to_s": details["to"]})
    log = EventLog(Path.cwd() / workspace.EVENTS)
    log.append(Event("render_started", project, details))
    started = time.monotonic()
    try:
        result = job()
    except BaseException as error:
        details |= {"seconds": round(time.monotonic() - started, 1), "reason": _failure_reason(error)}
        log.append(Event("render_failed", project, details))
        raise
    log.append(Event("render_finished", project, details | {"seconds": round(time.monotonic() - started, 1)}))
    console.success(f"rendered: {result}")
    return result


def _is_preview(args: argparse.Namespace) -> bool:
    return args.start is not None or args.end is not None


def _measures_loudness(args: argparse.Namespace) -> bool:
    return not args.skip_loudness and not _is_preview(args)


def _report_steady(clips: Sequence[tuple[str, Plan]]) -> None:
    """Name the zoom of every stabilized clip, because it takes away the edge of the picture."""
    facts = [{"clip": name, "zoom": round(plan.zoom, 3), "strength": round(plan.used, 2)} for name, plan in clips]
    console.provide(stabilized=facts)
    for name, plan in clips:
        message = f"{name}: stabilized, zoom {plan.zoom:.0%}"
        if plan.used == plan.asked:
            console.success(message)
            continue
        advice = "Look at the clip in the film, a calmer recording gives a steadier picture"
        weaker = f"strength {plan.used:.2f} instead of {plan.asked:.2f}, because more would cut off too much"
        console.warning(f"{message}, {weaker}. {advice}")


def _warn_about_length(project: Path, fps: int, page: float | None = None) -> None:
    for note in length_notes(project, fps, page):
        console.warning(note)


def load_motion(args: argparse.Namespace, path: Path, settings: Settings, given: Given) -> motion.MotionSpec:
    """Load an animated film as it is rendered. Another frame rate or quality also replaces the samples of its file."""
    spec = replace(motion.load_spec(path, settings.ratio, given), fps=settings.fps)
    if args.fps or args.quality or "samples" not in read_json(path):
        return replace(spec, samples=settings.quality.samples(spec.fps, spec.shutter))
    return spec


def _render_motion(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> LoudnessTarget | None:
    root = Path.cwd()
    spec = load_motion(args, path, settings, params.given(args))
    checks.require_renderable(spec)
    target = loudness_target(args.project_dir, settings.platform)
    spec = with_target(spec, target)
    span = choose_span(args.start, args.end, spec.duration, spec.fps) if _is_preview(args) else None
    size, quality, workers = settings.size, settings.quality, args.workers or choose("workers").value
    warn = partial(_warn_about_length, args.project_dir, spec.fps)
    inspect = None if span else partial(safe_area.warn, spec, (settings.platform, *settings.others))

    render = partial(motion_render.render, spec, root, out, size=size, quality=quality, workers=workers, span=span)

    def job() -> Path:
        with stems.saving(args, out, _output(args, args.chosen), spec.frames / spec.fps) as on_sound:
            return render(
                on_length=warn,
                on_steady=_report_steady,
                inspect=inspect,
                on_sound=on_sound,
                on_animations=animations.report,
            )

    _logged(args, "motion", settings, span, job)
    return target if _measures_loudness(args) and (spec.score is not None or has_sound(out)) else None


def _report_voice(spec: film.FilmSpec, root: Path) -> None:
    """Say how clear the voice is over the music, before the long part of a render."""
    difference = voice_over_music(spec, root)
    console.provide(voice_over_music_db=difference)
    if difference is None:
        return
    decibels = round(difference)
    message = f"voice is {abs(decibels)} dB {'above' if decibels >= 0 else 'below'} the music"
    if decibels >= MIN_VOICE_OVER_MUSIC_DB:
        console.success(message)
    else:
        advice = "lower the volume of music or raise duck_db in film.json"
        console.warning(f"{message}, it needs at least {MIN_VOICE_OVER_MUSIC_DB:g} dB to be clear: {advice}")


def _report_steady_scenes(spec: film.FilmSpec, root: Path) -> None:
    """Measure the shake before the long part of a render, which then takes the result from the cache."""
    if any(scene.clip and strength(scene.clip.stabilize) for scene in spec.scenes):
        parts = steadied(read_parts(spec, root), root, spec.fps)
        _report_steady([(part.clip.file, part.plan) for part in parts if part.plan is not None])


def _warn_about_loud_clips(spec: film.FilmSpec, root: Path) -> None:
    for number, decibels in loud_clips(spec, root).items():
        side = "above" if decibels >= 0 else "below"
        console.warning(
            f"voice is {abs(decibels)} dB {side} the clip in scene {number}, it needs at least "
            f"{MIN_VOICE_OVER_MUSIC_DB:g} dB to be clear: lower the volume of the clip"
        )


def _render_film(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> LoudnessTarget | None:
    root = Path.cwd()
    spec = film.load_spec(path, settings.ratio, params.given(args), platform=settings.platform)
    spec = replace(spec, fps=settings.fps, provider=args.provider or spec.provider)
    checks.require_renderable(spec)
    target = loudness_target(args.project_dir, settings.platform)
    spec = with_target(spec, target)
    recordings = [root / file for file in spec.recordings]
    require_unused(out, recordings)
    provider = require_provider(spec.provider)
    span = choose_span(args.start, args.end, spec.duration_s, spec.fps) if _is_preview(args) else None
    _warn_about_length(args.project_dir, spec.fps)
    if span is None:
        checks.warn_about_platform(spec, settings.platform)

    def job() -> Path:
        _report_voice(spec, root)
        _report_steady_scenes(spec, root)
        _warn_about_loud_clips(spec, root)
        length = round(spec.duration_s * spec.fps) / spec.fps
        with stems.saving(args, out, _output(args, args.chosen), length, recordings) as on_sound:
            return provider.render(spec, root, out, settings.size, settings.quality, span, on_sound)

    _logged(args, provider.name, settings, span, job)
    return after_volume(target, spec) if _measures_loudness(args) and has_sound(out) else None


def _output(args: argparse.Namespace, chosen: Chosen) -> Path:
    """Choose the MP4 file. A preview never replaces the full render."""
    project: Path = args.project_dir
    folder = results_place(project) if args.out else claim_results(project)
    name = params.named(ratio.named(project, project_name(project), ratio.chosen(args)), chosen)
    full: Path = folder / f"{name}.mp4"
    if not _is_preview(args):
        return args.out or full
    out: Path = args.out or full.with_name(f"{full.stem}.preview.mp4")
    if out.resolve() == full.resolve():
        raise ValueError(f"a preview cannot replace the full render {full}, choose another --out")
    return out


def film_file(args: argparse.Namespace) -> Path:
    """Return the file that the film is made from, and refuse options that have no effect on it."""
    path = checks.require_engine_file(args.project_dir)
    if path.name == "motion.json" and path.with_name("film.json").is_file():
        print(f"Note: {path.parent} has motion.json and film.json, so motion.json is rendered.")
    refuse_options_without_effect(args, path)
    return path


def refuse_options_without_effect(args: argparse.Namespace, path: Path) -> None:
    if path.name == "motion.json" and args.provider is not None:
        raise ValueError(f"--provider works only with film.json, and {path} is rendered by the motion engine")
    if path.name == "film.json" and args.workers is not None:
        raise ValueError(f"--workers works only with motion.json, and {path} is rendered by its film provider")
    if args.stems and _is_preview(args):
        raise ValueError("--stems saves only the whole film, remove --from and --to")


def make_film(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> LoudnessTarget | None:
    """Render the film with its engine and return the loudness that it should have, or None when nobody measures it."""
    engine = _render_motion if path.name == "motion.json" else _render_film
    return versions.run_engine(engine, project_name(args.project_dir), args, path, out, settings)


def check_film(
    args: argparse.Namespace, path: Path, film: Path, settings: Settings, target: LoudnessTarget | None
) -> tuple[int, float | None]:
    """Check what is the same on every platform. Return the exit code and the measured loudness."""
    _warn_about_parts(args, path, film, settings)
    check_after_render(args.project_dir, film, _output(args, args.chosen))
    return (0, None) if target is None else _report_loudness(film, target)


@console.progress()
def run(args: argparse.Namespace) -> int:
    """Render the film of a project and check it. The exit code is 1 when a check fails."""
    project: Path = args.project_dir
    path = film_file(args)
    out = _output(args, params.choose(args, path))
    require_type(out, ".mp4")
    settings = resolve(project, Choice(args.fps, args.size, args.quality, args.ratio))
    for problem in (*settings.footage_warnings, *cut_freshness.notes(project)):
        console.warning(problem)
    console.provide(project=project, film_file=path)
    console.show(f"Settings: {settings}", settings=json_data.render_settings(settings))
    length = None if _is_preview(args) else film_length(project)
    conflicts = film_conflicts(settings.platform, settings.ratio, length)
    for conflict in settings.platform.conflicts(settings.size) + conflicts:
        print(f"Note: {conflict}.")
    loudness = make_film(args, path, out, settings)
    if _is_preview(args):
        print("Note: file size, picture and loudness are checked only for the whole film.")
        return 0
    progress.start("checks")
    code = report_file_size(out, settings.platform)
    return max(code, check_film(args, path, out, settings, loudness)[0])


def _motion_sheet(args: argparse.Namespace, path: Path, out: Path, draw: SheetDrawer | None = None) -> list[float]:
    """Draw the sheet. It needs no frame rate or size, so both are given and the footage is not analysed."""
    shape = ratio.chosen(args)
    spec = motion.load_spec(path, shape, params.given(args))
    times = args.at or [spec.duration * (index + 0.5) / REVIEW_FRAMES for index in range(REVIEW_FRAMES)]
    for time_s in times:
        require_moment(time_s, spec.duration)
    checks.require_renderable(spec)
    platform = resolve(args.project_dir, Choice(spec.fps, "1080p")).platform
    zones = platform.zones_for(shape) if args.zones else None
    draw = draw or motion_render.contact_sheet
    draw(spec, Path.cwd(), times, out, zones, on_animations=animations.report)
    return times


def _film_sheet(args: argparse.Namespace, path: Path, out: Path) -> list[float]:
    """Draw the sheet at the frame rate of the render, because a text film changes only on whole frames."""
    settings = resolve(args.project_dir, Choice(None, "1080p", ratio=args.ratio))
    for problem in settings.footage_warnings:
        console.warning(problem)
    spec = replace(film.load_spec(path, settings.ratio, params.given(args)), fps=settings.fps)
    chosen = [frame_at(second, spec.duration_s, spec.fps).first for second in args.at or ()]
    checks.require_renderable(spec)
    checks.warn_about_platform(spec, settings.platform)
    frames = chosen or sheet.review_frames(spec, REVIEW_FRAMES)
    zones = settings.platform.zones_for(settings.ratio) if args.zones else None
    sheet.contact_sheet(spec, Path.cwd(), frames, out, zones)
    return [frame / spec.fps for frame in frames]


def save_sheet(args: argparse.Namespace, path: Path, draw: SheetDrawer | None = None) -> None:
    """Save the review sheet of the film that a render would make. ``draw`` can keep a browser open for motion.json."""
    name = params.named(ratio.named(args.project_dir, "frames", ratio.chosen(args)), params.choose(args, path))
    out: Path = args.out or claim_results(args.project_dir) / f"{name}.png"
    require_type(out, ".png")
    times = _motion_sheet(args, path, out, draw) if path.name == "motion.json" else _film_sheet(args, path, out)
    console.provide(times_s=times)
    console.success(f"saved a sheet of {len(times)} frames: {out}")


def explain_zones(args: argparse.Namespace, path: Path) -> None:
    if args.zones:
        platforms.explain(target_platform(read_json(path.with_name("reel.json"))))


def _frames(args: argparse.Namespace) -> int:
    path = checks.require_engine_file(args.project_dir)
    explain_zones(args, path)
    save_sheet(args, path)
    return 0


def _loudness(args: argparse.Namespace) -> int:
    return print_report(args.file, target_of(args.file, args.target))


def add_settings(parser: argparse.ArgumentParser) -> None:
    """Add the options that decide how a whole film is rendered."""
    parser.add_argument(
        "--provider", choices=tuple(PROVIDERS), help="engine for film.json only (default: the one set in the file)"
    )
    parser.add_argument("--fps", type=int, choices=FRAME_RATES, help="frame rate (default: project or recommendation)")
    parser.add_argument("--size", choices=tuple(SIZES), help="output size (default: project or recommendation)")
    ratio.add_option(parser)
    parser.add_argument("--quality", choices=tuple(QUALITIES), help="encoder effort and motion blur density")
    workers = f"browsers for motion.json only (default: {SETTINGS['workers'].built_in})"
    parser.add_argument("--workers", type=positive, help=workers)
    parser.set_defaults(stems=False, given=None, values=None, params=None, chosen=Chosen())


def add_sheet_options(parser: argparse.ArgumentParser) -> None:
    """Add the options that decide what a review sheet shows."""
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--at", type=float, nargs="+", metavar="SECOND", help="exact moments of the film")
    ratio.add_option(parser)
    parser.add_argument("--zones", action="store_true", help="shade what the platform covers and the side margins")
    parser.add_argument("--out", type=Path, help="PNG file (default: out/frames.png)")
    params.add_options(parser)


def register(commands: Commands) -> None:
    render = commands.add_parser("render", help="render data/motion.json or data/film.json to MP4")
    render.add_argument("project_dir", type=Path)
    add_settings(render)
    render.add_argument("--out", type=Path, help="output MP4 file")
    render.add_argument("--skip-loudness", action="store_true", help="do not measure loudness after the render")
    render.add_argument(
        "--skip-picture-check", action="store_true", help="do not look for black, frozen and silent parts"
    )
    render.add_argument("--from", dest="start", type=float, metavar="SECOND", help="render a preview from this moment")
    render.add_argument("--to", dest="end", type=float, metavar="SECOND", help="render a preview up to this moment")
    render.add_argument(
        "--keep", action="store_true", default=None, help="also save the film as a version, see reels versions"
    )
    render.add_argument("--stems", action="store_true", help=stems.HELP)
    params.add_options(render)
    render.set_defaults(handler=run)

    frames = commands.add_parser("frames", help="save a review sheet with frames of the film")
    add_sheet_options(frames)
    frames.set_defaults(handler=_frames)

    loudness = commands.add_parser("loudness", help="measure the loudness and peaks of a finished file (needs ffmpeg)")
    loudness.add_argument("file", type=Path)
    loudness.add_argument(
        "--target", type=float, help=f"loudness in LUFS (default: the target of its project, or {TARGET_LUFS:g})"
    )
    loudness.set_defaults(handler=_loudness)
