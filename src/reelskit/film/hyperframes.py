from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from math import isinf
from pathlib import Path

from reelskit import progress
from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import Quality, Size
from reelskit.delivery.timing import Span
from reelskit.film.soundtrack import has_sound
from reelskit.film.spec import FilmSpec
from reelskit.sound.loudness import analyse, loudnorm_after

PROGRAM = "hyperframes"
VERSION = "0.10.63"
INSTALL = f"npm install -g {PROGRAM}@{VERSION}"
PRIVATE = {"HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1", "NO_COLOR": "1"}
NO_BACKGROUND = {"HYPERFRAMES_NO_WARM_CHECK": "1"}
INTERMEDIATE_CRF = 6
PRESETS = {"9:16": "portrait", "1:1": "square", "16:9": "landscape"}
CAPTURED_FRAME = re.compile(rb'@hf-progress \{"code":"capture","done":(\d+)')
FAILURE_SIGN = "\N{BALLOT X}"
DETAILS_LIMIT = 600


def _run(command: list[str], name: str, stdout: int = subprocess.PIPE) -> str:
    """Run a program and return its output. HyperFrames writes its reason after a sign, below its other messages."""
    environment = os.environ | PRIVATE | NO_BACKGROUND
    result = subprocess.run(
        command,
        env=environment,
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = result.stdout or ""
    if result.returncode != 0:
        _, sign, reason = result.stderr.rpartition(FAILURE_SIGN)
        details = reason.strip()[:DETAILS_LIMIT] if sign else (reason.strip() or output.strip())[-DETAILS_LIMIT:]
        raise RuntimeError(f"{name} failed: {details or f'exit code {result.returncode}'}")
    return output


def build_capture_command(program: str, spec: FilmSpec, root: Path, span: Span, out: Path, size: Size) -> list[str]:
    """Build the command that draws a range of frames, at the layout size or in 4K.

    HyperFrames has no preset for every ratio. Without one it keeps the layout size, and ``ffmpeg`` scales the film.
    """
    page = (root / (spec.composition or "")).resolve()
    command = [program, "render", str(page.parent), "--output", str(out), "--fps", str(spec.fps), "--sdr"]
    if page.name != "index.html":
        command += ["--composition", page.name]
    command += ["--start", f"{span.start:.6f}", "--end", f"{span.start + span.duration:.6f}"]
    if (preset := PRESETS.get(spec.ratio.name)) is None:
        return command
    return [*command, "--resolution", f"{preset}-4k" if size.scale > 1 else preset]


def _capture(spec: FilmSpec, root: Path, span: Span, out: Path, size: Size, *options: str) -> None:
    program = shutil.which(PROGRAM)
    if program is None:
        raise RuntimeError(f"{PROGRAM} was not found in PATH")
    with progress.read_frames(CAPTURED_FRAME, first=1) as output:
        _run([*build_capture_command(program, spec, root, span, out, size), *options], PROGRAM, output)


def _require_length(file: Path, spec: FilmSpec, span: Span) -> None:
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames"]
    frames = int(_run([*command, "-of", "default=nw=1:nk=1", str(file)], "ffprobe"))
    if frames < len(span.frames):
        length = span.start + frames / spec.fps
        raise RuntimeError(f"the composition ends at {length:g} s, but duration_s in film.json is {spec.duration_s:g}")


def _sound(raw: Path, spec: FilmSpec, whole: bool) -> list[str]:
    """Level the sound of a whole film. A preview keeps the volume of the composition, because its rest is unknown."""
    if not has_sound(raw):
        return []
    arguments = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    if whole and not isinf((measured := analyse(raw, target=spec.lufs)).integrated):
        arguments += ["-af", f"{loudnorm_after(measured, spec.lufs)},aresample=48000"]
    return arguments


def render(spec: FilmSpec, root: Path, out: Path, size: Size, quality: Quality, span: Span | None = None) -> Path:
    """Draw the film with HyperFrames, then encode it with the settings that all engines share."""
    part = span or Span(0, round(spec.duration_s * spec.fps), spec.fps)
    with replacing(out) as target, tempfile.TemporaryDirectory(prefix="reels-hyperframes-") as temporary:
        raw = Path(temporary) / "raw.mp4"
        progress.start("frames", len(part.frames), later=None)
        effort = "draft" if quality.name == "draft" else "high"
        _capture(spec, root, part, raw, size, "--quality", effort, "--crf", str(INTERMEDIATE_CRF))
        _require_length(raw, spec, part)
        progress.start("joining", len(part.frames))
        command = ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-map", "0:v:0"]
        picture = f"{video_filter(size.width, size.height, 'lanczos')},{progress.FRAME_FILTER}"
        command += ["-vf", picture, *video_arguments(spec.fps, size, quality)]
        command += [*_sound(raw, spec, span is None), "-t", f"{part.duration:.6f}"]
        command += ["-movflags", "+faststart", str(target)]
        with progress.read_frames() as output:
            _run(command, "ffmpeg", output)
    return out


def still(spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path:
    """Save one frame as PNG, without video compression."""
    with tempfile.TemporaryDirectory(prefix="reels-hyperframes-") as temporary:
        folder = Path(temporary) / "frames"
        _capture(spec, root, frame, folder, size, "--format", "png-sequence")
        picture = next(iter(sorted(folder.glob("*.png"))), None)
        if picture is None:
            raise RuntimeError(f"the composition has no picture at {frame.start:g} s")
        scale = f"scale={size.width}:{size.height}:flags=lanczos"
        command = ["ffmpeg", "-y", "-v", "error", "-i", str(picture), "-vf", scale]
        _run([*command, "-frames:v", "1", "-update", "1", str(out)], "ffmpeg")
    return out


def build_snapshot_command(program: str, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[str]:
    page = (root / (spec.composition or "")).resolve()
    source = page.parent if page.name == "index.html" else page
    moments = ",".join(str(frame / spec.fps) for frame in frames)
    return [program, "snapshot", str(source), "--at", moments, "--no-end", "--output", str(folder), "--json"]


def stills(spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]:
    """Save chosen frames as PNG files of the layout size. One snapshot starts the browser once for all of them."""
    program = shutil.which(PROGRAM)
    if program is None:
        raise RuntimeError(f"{PROGRAM} was not found in PATH")
    report = json.loads(_run(build_snapshot_command(program, spec, root, frames, folder), PROGRAM))
    return [Path(picture["path"]) for picture in report["frames"]]
