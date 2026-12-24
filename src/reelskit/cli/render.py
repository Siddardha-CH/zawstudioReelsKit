from __future__ import annotations

import argparse
import math
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands, positive
from reelskit.delivery.profiles import QUALITIES, SIZES, Platform
from reelskit.delivery.settings import Choice, Settings, engine_file, read_json, resolve, target_platform
from reelskit.delivery.timing import Span, choose_span, require_moment
from reelskit.film import spec as film
from reelskit.film.providers import require_provider
from reelskit.film.soundtrack import has_sound
from reelskit.film.validation import validate_film
from reelskit.integrations.events import Event, EventLog
from reelskit.motion import render as motion_render
from reelskit.motion import spec as motion
from reelskit.project import workspace
from reelskit.sound.loudness import NoSoundTrackError, measure_integrated_lufs, within_target
from reelskit.standards import FRAME_RATES, TARGET_LUFS

REVIEW_FRAMES = 24
DEFAULT_WORKERS = 6
FAILURE_REASONS: tuple[tuple[type[BaseException], str], ...] = (
    (KeyboardInterrupt, "stopped by the user"),
    (FileNotFoundError, "missing file"),
    (PermissionError, "no access to a file"),
    (OSError, "file error"),
    (ValueError, "invalid film"),
    (RuntimeError, "engine error"),
)


def _report_loudness(file: Path, target: float) -> int:
    try:
        measured = measure_integrated_lufs(file)
    except NoSoundTrackError as error:
        print(console.status(False, str(error)))
        return 1
    if math.isinf(measured):
        print(console.status(False, f"the sound track is silent: {file.name}"))
        return 1
    ok = within_target(measured, target)
    print(console.status(ok, f"loudness {measured:.1f} LUFS (target {target:g})"))
    return 0 if ok else 1


def _report_file_size(file: Path, platform: Platform) -> int:
    megabytes = file.stat().st_size / 1e6
    ok = platform.max_megabytes is None or megabytes <= platform.max_megabytes
    limit = "no stated limit" if platform.max_megabytes is None else f"limit {platform.max_megabytes} MB"
    print(console.status(ok, f"file size {megabytes:.1f} MB ({platform.name}: {limit})"))
    return 0 if ok else 1


def _failure_reason(error: BaseException) -> str:
    """Name the kind of failure. The message itself can hold file paths, so it never reaches the log."""
    return next((reason for kind, reason in FAILURE_REASONS if isinstance(error, kind)), "unexpected error")


def _logged(project: str, provider: str, settings: Settings, span: Span | None, job: Callable[[], Path]) -> Path:
    """Run a render and record how it started and ended."""
    details: dict[str, str | int | float | bool] = {
        "provider": provider,
        "fps": settings.fps,
        "size": settings.size.name,
        "quality": settings.quality.name,
    }
    if span is not None:
        details |= {"preview": True, "from": span.start, "to": span.start + span.duration}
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


def _render_motion(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> float | None:
    root = Path.cwd()
    spec = replace(motion.load_spec(path), fps=settings.fps)
    if args.fps or args.quality or "samples" not in read_json(path):
        spec = replace(spec, samples=settings.quality.samples(spec.fps, spec.shutter))
    if problems := motion.problems(spec, root):
        raise ValueError("; ".join(problems))
    span = choose_span(args.start, args.end, spec.duration, spec.fps) if _is_preview(args) else None
    size, quality, workers = settings.size, settings.quality, args.workers or DEFAULT_WORKERS

    def job() -> Path:
        return motion_render.render(spec, root, out, size=size, quality=quality, workers=workers, span=span)

    _logged(args.project_dir.name, "motion", settings, span, job)
    return spec.audio_lufs if spec.score is not None and _measures_loudness(args) else None


def _render_film(args: argparse.Namespace, path: Path, out: Path, settings: Settings) -> float | None:
    root = Path.cwd()
    spec = film.load_spec(path)
    spec = replace(spec, fps=settings.fps, provider=args.provider or spec.provider)
    if problems := validate_film(spec, root):
        raise ValueError("; ".join(problems))
    provider = require_provider(spec.provider)
    span = choose_span(args.start, args.end, spec.duration_s, spec.fps) if _is_preview(args) else None

    def job() -> Path:
        return provider.render(spec, root, out, settings.size, settings.quality, span)

    _logged(args.project_dir.name, provider.name, settings, span, job)
    return spec.expected_lufs if _measures_loudness(args) and has_sound(out) else None


def _output(args: argparse.Namespace) -> Path:
    """Choose the MP4 file. A preview never replaces the full render."""
    folder, name = args.project_dir / "out", args.project_dir.name
    full: Path = folder / f"{name}.mp4"
    if not _is_preview(args):
        return args.out or full
    out: Path = args.out or folder / f"{name}.preview.mp4"
    if out.resolve() == full.resolve():
        raise ValueError(f"a preview cannot replace the full render {full}, choose another --out")
    return out


def _refuse_options_without_effect(args: argparse.Namespace, path: Path) -> None:
    if path.name == "motion.json" and args.provider is not None:
        raise ValueError(f"--provider works only with film.json, and {path} is rendered by the motion engine")
    if path.name == "film.json" and args.workers is not None:
        raise ValueError(f"--workers works only with motion.json, and {path} is rendered by its film provider")


def _render(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = engine_file(project)
    if path is None:
        raise FileNotFoundError(f"no motion.json or film.json in {project / 'data'}")
    if (project / "data" / "film.json").is_file() and path.name == "motion.json":
        print(f"Note: {path.parent} has motion.json and film.json, so motion.json is rendered.")
    _refuse_options_without_effect(args, path)
    out = _output(args)
    settings = resolve(project, Choice(args.fps, args.size, args.quality))
    print(f"Settings: {settings}")
    for conflict in settings.platform.conflicts(settings.size):
        print(f"Note: {conflict}.")
    engine = _render_motion if path.name == "motion.json" else _render_film
    loudness = engine(args, path, out, settings)
    if _is_preview(args):
        print("Note: file size and loudness are checked only for the whole film.")
        return 0
    code = _report_file_size(out, settings.platform)
    return code if loudness is None else max(code, _report_loudness(out, loudness))


def _frames(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = project / "data" / "motion.json"
    if not path.is_file():
        if (project / "data" / "film.json").is_file():
            raise ValueError(
                f"reels frames works only with animated films (data/motion.json), and {project / 'data'} "
                "has only film.json. Use reels cover --at SECOND for a picture of one moment"
            )
        raise FileNotFoundError(f"no motion.json in {project / 'data'}")
    spec = motion.load_spec(path)
    times = args.at or [spec.duration * (index + 0.5) / REVIEW_FRAMES for index in range(REVIEW_FRAMES)]
    for time_s in times:
        require_moment(time_s, spec.duration)
    if problems := motion.problems(spec, Path.cwd()):
        raise ValueError("; ".join(problems))
    platform = target_platform(read_json(project / "data" / "reel.json"))
    zones = platform.zones if args.zones else None
    out = motion_render.contact_sheet(spec, Path.cwd(), times, args.out or project / "out" / "frames.png", zones)
    console.success(f"saved a sheet of {len(times)} frames: {out}")
    return 0


def _loudness(args: argparse.Namespace) -> int:
    return _report_loudness(args.file, args.target)


def register(commands: Commands) -> None:
    render = commands.add_parser("render", help="render data/motion.json or data/film.json to MP4")
    render.add_argument("project_dir", type=Path)
    render.add_argument("--provider", help="engine for film.json only (default: the one set in the file)")
    render.add_argument("--out", type=Path, help="output MP4 file")
    render.add_argument("--skip-loudness", action="store_true", help="do not measure loudness after the render")
    render.add_argument("--fps", type=int, choices=FRAME_RATES, help="frame rate (default: project or recommendation)")
    render.add_argument("--size", choices=tuple(SIZES), help="output size (default: project or recommendation)")
    render.add_argument("--quality", choices=tuple(QUALITIES), help="encoder effort and motion blur density")
    render.add_argument("--from", dest="start", type=float, metavar="SECOND", help="render a preview from this moment")
    render.add_argument("--to", dest="end", type=float, metavar="SECOND", help="render a preview up to this moment")
    render.add_argument("--workers", type=positive, help=f"browsers for motion.json only (default: {DEFAULT_WORKERS})")
    render.set_defaults(handler=_render)

    frames = commands.add_parser("frames", help="save a review sheet with frames of a motion.json film")
    frames.add_argument("project_dir", type=Path)
    frames.add_argument("--at", type=float, nargs="+", metavar="SECOND", help="exact moments of the film")
    frames.add_argument("--zones", action="store_true", help="shade what the platform covers and the side margins")
    frames.add_argument("--out", type=Path, help="PNG file (default: out/frames.png)")
    frames.set_defaults(handler=_frames)

    loudness = commands.add_parser("loudness", help="measure the loudness of a finished file (needs ffmpeg)")
    loudness.add_argument("file", type=Path)
    loudness.add_argument("--target", type=float, default=TARGET_LUFS)
    loudness.set_defaults(handler=_loudness)
