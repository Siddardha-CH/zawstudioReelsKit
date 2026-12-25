from __future__ import annotations

import contextlib
import importlib.util
import math
import queue
import runpy
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import BinaryIO, cast

from reelskit.delivery.encoding import video_arguments
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import QUALITIES, SIZES, Quality, Size, Zones
from reelskit.delivery.timing import Span
from reelskit.motion.camera import Camera, MotionError
from reelskit.motion.server import serve
from reelskit.motion.spec import MotionSpec
from reelskit.standards import SAFE_MARGIN

PACKAGES = ("numpy", "scipy", "playwright")
PACKAGES_FIX = 'python -m pip install -e ".[motion]"'
CHUNK_FRAMES = 24
FFMPEG = ["ffmpeg", "-v", "error", "-y"]
ZONE_COLOR = "color=red@0.35:t=fill"


def _run(command: list[str], data: bytes | None = None) -> None:
    result = subprocess.run(command, input=data, capture_output=True, check=False)
    if result.returncode != 0:
        raise MotionError(result.stderr.decode("utf-8", "replace").strip()[-1500:] or "ffmpeg failed")


def packages_fix() -> str:
    root = Path.cwd().resolve()
    if (root / "pyproject.toml").is_file() and Path(__file__).resolve() == root / "src/reelskit/motion/render.py":
        return PACKAGES_FIX
    return 'python -m pip install "zawstudioReelsKit[motion]"'


def _require_tools() -> None:
    missing = [name for name in PACKAGES if importlib.util.find_spec(name) is None]
    if missing:
        raise MotionError(f"missing packages: {', '.join(missing)}. Run: {packages_fix()}")
    if shutil.which("ffmpeg") is None:
        raise MotionError("ffmpeg was not found in PATH")


def _encode_chunk(camera: Camera, frames: range, spec: MotionSpec, target: Path) -> None:
    """Capture a run of frames and average their shutter samples into a near-lossless segment."""
    count = spec.samples
    blend = f"tmix=frames={count},select='eq(mod(n,{count}),{count - 1})'," if count > 1 else ""
    command = [*FFMPEG, "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(spec.fps), "-i", "-"]
    command += ["-vf", f"{blend}setpts=N/({spec.fps}*TB),format=yuv444p", "-fps_mode", "passthrough"]
    command += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "6", str(target)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        pipe = cast(BinaryIO, process.stdin)
        with contextlib.suppress(BrokenPipeError):
            for frame in frames:
                pipe.write(b"".join(camera.expose(spec.sample_times(frame))))
        _, errors = process.communicate()
    if process.returncode != 0:
        raise MotionError(errors.decode("utf-8", "replace")[-1500:])


def _segment_list(folder: Path, segments: list[Path]) -> Path:
    """List the segments for the concat demuxer by name, so quotes and letters in the folder path don't matter.

    ffmpeg reads the names relative to the list, and the segments are in the same folder.
    """
    listing = folder / "segments.txt"
    listing.write_text("".join(f"file '{segment.name}'\n" for segment in segments), encoding="utf-8")
    return listing


def _capture(spec: MotionSpec, frames: range, root: Path, folder: Path, workers: int, scale: float) -> list[Path]:
    """Render the frames with several browsers that pull small chunks from a shared queue."""
    from playwright.sync_api import sync_playwright

    chunks = [frames[start : start + CHUNK_FRAMES] for start in range(0, len(frames), CHUNK_FRAMES)]
    targets = [folder / f"{chunk.start:06d}.mp4" for chunk in chunks]
    jobs: queue.SimpleQueue[tuple[range, Path]] = queue.SimpleQueue()
    for job in zip(chunks, targets, strict=True):
        jobs.put(job)
    failures: list[Exception] = []

    def work(url: str) -> None:
        try:
            with sync_playwright() as playwright:
                camera = Camera(playwright, url, spec, scale)
                with contextlib.suppress(queue.Empty):
                    while not failures:
                        chunk, target = jobs.get_nowait()
                        _encode_chunk(camera, chunk, spec, target)
                camera.close()
        except Exception as error:
            failures.append(error)

    with serve(root) as base:
        threads = [threading.Thread(target=work, args=(f"{base}/{spec.page}",)) for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    if failures:
        raise MotionError(str(failures[0])) from failures[0]
    return targets


def _compose_score(spec: MotionSpec, root: Path, target: Path) -> Path | None:
    if spec.score is None:
        return None
    from reelskit.sound.mix import write_wav

    sound = runpy.run_path(str(root / spec.score))["compose"]()
    try:
        return write_wav(target, sound)
    except ValueError as error:
        raise ValueError(f"compose() in {spec.score}: {error}") from None


def render(
    spec: MotionSpec,
    root: Path,
    out: Path,
    *,
    size: Size = SIZES["1080p"],
    quality: Quality = QUALITIES["standard"],
    workers: int = 6,
    span: Span | None = None,
) -> Path:
    """Render the animated film, or one span of it, with its soundtrack to a social-ready MP4."""
    _require_tools()
    span = span or Span(0, spec.frames, spec.fps)
    with replacing(out) as target, tempfile.TemporaryDirectory(prefix="reels-") as temporary:
        folder = Path(temporary)
        audio = _compose_score(spec, root, folder / "score.wav")
        segments = _capture(spec, span.frames, root, folder, workers, size.scale)
        command = [*FFMPEG, "-f", "concat", "-safe", "0", "-i", str(_segment_list(folder, segments))]
        if audio is not None:
            command += ["-ss", f"{span.start:.6f}", "-i", str(audio), "-c:a", "aac", "-b:a", "320k", "-ar", "48000"]
        picture = f"scale={size.width}:{size.height}:out_color_matrix=bt709:out_range=tv,format=yuv420p"
        command += ["-vf", picture, *video_arguments(spec.fps, size, quality)]
        command += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
        command += ["-t", f"{span.duration:.6f}", "-movflags", "+faststart", str(target)]
        _run(command)
    return out


def still(spec: MotionSpec, root: Path, second: float, out: Path, size: Size) -> Path:
    """Save one moment of the film as PNG at the output size, without motion blur."""
    _require_tools()
    from playwright.sync_api import sync_playwright

    with serve(root) as base, sync_playwright() as playwright:
        camera = Camera(playwright, f"{base}/{spec.page}", spec, size.scale)
        picture = camera.photograph(second)
        camera.close()
    out.write_bytes(picture)
    return out


def _zone_filter(zones: Zones) -> str:
    """Shade the zones that an app covers and the side margins."""
    side = f"y={zones.top}:w={SAFE_MARGIN}:h=ih-{zones.top + zones.bottom}"
    boxes = (
        f"x=0:y=0:w=iw:h={zones.top}",
        f"x=0:y=ih-{zones.bottom}:w=iw:h={zones.bottom}",
        f"x=0:{side}",
        f"x=iw-{SAFE_MARGIN}:{side}",
    )
    return "format=yuv444p," + "".join(f"drawbox={box}:{ZONE_COLOR}," for box in boxes)


def contact_sheet(
    spec: MotionSpec, root: Path, times: list[float], out: Path, zones: Zones | None = None, columns: int = 6
) -> Path:
    """Capture chosen moments without motion blur and tile them into one review image, with ``zones`` shaded."""
    _require_tools()
    from playwright.sync_api import sync_playwright

    out.parent.mkdir(parents=True, exist_ok=True)
    with serve(root) as base, sync_playwright() as playwright:
        camera = Camera(playwright, f"{base}/{spec.page}", spec)
        shots = [camera.shoot(time) for time in times]
        camera.close()
    shade = _zone_filter(zones) if zones else ""
    tiles = f"{shade}scale=360:-2,tile={columns}x{math.ceil(len(times) / columns)}:padding=8"
    command = [*FFMPEG, "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-", "-vf", tiles, "-frames:v", "1", str(out)]
    _run(command, b"".join(shots))
    return out
