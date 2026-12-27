from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO, cast
from urllib.parse import quote

from reelskit import progress
from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import QUALITIES, SIZES, Quality, Size, Zones
from reelskit.delivery.sheet import sheet_filter
from reelskit.delivery.timing import Span
from reelskit.film.soundtrack import SoundReport, Track
from reelskit.film.stabilize import SteadyReport
from reelskit.motion.animations import AnimationReport, Animations, joined
from reelskit.motion.camera import Camera, FilmBrowser, MotionError
from reelskit.motion.clips import ClipPictures, shown_moments
from reelskit.motion.cue_labels import strip_filter
from reelskit.motion.cue_sound import save_cue_sound
from reelskit.motion.score import level_score, load_score
from reelskit.motion.server import FilmServer, serve
from reelskit.motion.spec import MotionSpec
from reelskit.sound.cues import Cue, warn, warn_about_late
from reelskit.work_folder import shielded, work_folder

PACKAGES = ("numpy", "scipy", "playwright")
PACKAGES_FIX = 'python -m pip install -e ".[motion]"'
CHUNK_FRAMES = 24
POLL_S = 0.1
INTERRUPT_GRACE_S = 0.5
STOP_LIMIT_S = 3.0
JOINING_SHARE = 0.3
FFMPEG = ["ffmpeg", "-v", "error", "-y"]

type LengthReport = Callable[[float | None], None]
type Inspection[T] = Callable[[Camera], T]


def _await_interrupt() -> None:
    """Ctrl+C also ends ffmpeg and the browsers, so their failure can be seen before the interrupt that explains it."""
    time.sleep(INTERRUPT_GRACE_S)


@contextlib.contextmanager
def _ffmpeg(
    command: list[str], stdin: int | None = None, folder: Path | None = None
) -> Iterator[subprocess.Popen[bytes]]:
    """Run ffmpeg. An error or a stop in the block ends the process first, so it holds no file afterwards."""
    with (
        progress.read_frames() as output,
        subprocess.Popen(command, stdin=stdin, stdout=output, stderr=subprocess.PIPE, cwd=folder) as process,
    ):
        try:
            yield process
        except BaseException:
            with shielded():
                process.kill()
                process.wait()
                if process.stdin is not None:
                    with contextlib.suppress(OSError):
                        process.stdin.close()
            raise


def _errors(
    process: subprocess.Popen[bytes], data: bytes | None = None, check: Callable[[], None] = lambda: None
) -> str:
    """Wait for ffmpeg and return its messages. Short steps, because Windows cannot interrupt one long wait."""
    while True:
        try:
            _, errors = process.communicate(data, timeout=POLL_S)
            return errors.decode("utf-8", "replace").strip()[-1500:]
        except subprocess.TimeoutExpired:
            data = None
            check()


def _run(
    command: list[str],
    data: bytes | None = None,
    check: Callable[[], None] = lambda: None,
    folder: Path | None = None,
) -> None:
    with _ffmpeg(command, stdin=None if data is None else subprocess.PIPE, folder=folder) as process:
        errors = _errors(process, data, check)
    if process.returncode != 0:
        _await_interrupt()
        raise MotionError(f"ffmpeg failed: {errors}" if errors else "ffmpeg failed")


def packages_fix(extra: str = "motion") -> str:
    root = Path.cwd().resolve()
    if (root / "pyproject.toml").is_file() and Path(__file__).resolve() == root / "src/reelskit/motion/render.py":
        return PACKAGES_FIX.replace("motion", extra)
    return f'python -m pip install "zawstudioReelsKit[{extra}]"'


def _require_tools() -> None:
    missing = [name for name in PACKAGES if importlib.util.find_spec(name) is None]
    if missing:
        raise MotionError(f"missing packages: {', '.join(missing)}. Run: {packages_fix()}")
    if shutil.which("ffmpeg") is None:
        raise MotionError("ffmpeg was not found in PATH")


def _page_url(base: str, spec: MotionSpec) -> str:
    """Return the address of the film page. Signs such as ``#`` and ``%`` in a folder name have a meaning in a URL."""
    return f"{base}/{quote(Path(spec.page).as_posix())}"


class _Stop:
    """Stop signal for the workers. Each one gets it as KeyboardInterrupt, as if Ctrl+C had reached its own thread."""

    def __init__(self) -> None:
        self._requested = threading.Event()
        self._loops: set[asyncio.AbstractEventLoop] = set()

    def request(self) -> None:
        self._requested.set()
        for loop in tuple(self._loops):
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._interrupt, loop)

    def check(self) -> None:
        if self._requested.is_set():
            raise KeyboardInterrupt

    @contextlib.contextmanager
    def reaching(self, loop: asyncio.AbstractEventLoop) -> Iterator[None]:
        """Let the signal also end a wait for the browser, because a slow page can hold it for a long time."""
        self._loops.add(loop)
        try:
            self.check()
            yield
        finally:
            self._loops.discard(loop)

    def _interrupt(self, loop: asyncio.AbstractEventLoop) -> None:
        if loop in self._loops:
            raise KeyboardInterrupt


def _supervise(threads: list[threading.Thread], stop: _Stop) -> None:
    """Wait for the workers. An interrupt of the wait stops them and lets them close their files and browsers first."""
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive():
                thread.join(POLL_S)
    finally:
        with shielded():
            stop.request()
            deadline = time.monotonic() + STOP_LIMIT_S
            for thread in threads:
                if thread.is_alive():
                    thread.join(max(0.0, deadline - time.monotonic()))


def _encode_chunk(camera: Camera, frames: range, spec: MotionSpec, target: Path, stop: _Stop) -> None:
    """Capture a run of frames and average their shutter samples into a near-lossless segment.

    When ffmpeg ends early, the pipe breaks. The capture then stops and the message of ffmpeg is the one to show.
    """
    count = spec.samples
    blend = f"tmix=frames={count},select='eq(mod(n,{count}),{count - 1})'," if count > 1 else ""
    command = [*FFMPEG, "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(spec.fps), "-i", "-"]
    command += ["-vf", f"{blend}setpts=N/({spec.fps}*TB),format=yuv444p", "-fps_mode", "passthrough"]
    command += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "6", str(target)]
    with _ffmpeg(command, stdin=subprocess.PIPE) as process:
        pipe = cast(BinaryIO, process.stdin)
        for frame in frames:
            stop.check()
            samples = b"".join(camera.expose(spec.sample_times(frame)))
            try:
                pipe.write(samples)
            except OSError:
                break
            progress.advance()
        errors = _errors(process, check=stop.check)
    if process.returncode != 0:
        raise MotionError(f"ffmpeg failed: {errors}")


def _show_moment_before(camera: Camera, frame: int, spec: MotionSpec) -> None:
    """Draw the last moment before a part. Only a browser that saw an animation run notices that it was paused."""
    camera.expose(spec.sample_times(frame - 1)[-1:])


def _segment_list(folder: Path, segments: list[Path]) -> Path:
    """List the segments for the concat demuxer by name, so quotes and letters in the folder path don't matter.

    ffmpeg reads the names relative to the list, and the segments are in the same folder.
    """
    listing = folder / "segments.txt"
    listing.write_text("".join(f"file '{segment.name}'\n" for segment in segments), encoding="utf-8")
    return listing


def _capture(
    spec: MotionSpec,
    frames: range,
    root: Path,
    folder: Path,
    workers: int,
    scale: float,
    out: Path,
    on_length: LengthReport | None = None,
    on_steady: SteadyReport | None = None,
    inspect: Inspection[None] | None = None,
    on_animations: AnimationReport | None = None,
) -> list[Path]:
    """Render the frames with several browsers that pull small chunks from a shared queue.

    The browser that draws the first frame reports the length of the page before it starts. The first browser without
    frames left does the inspection, while the others still draw. The animations are reported after the last frame.
    """
    from playwright.sync_api import sync_playwright

    chunks = [frames[start : start + CHUNK_FRAMES] for start in range(0, len(frames), CHUNK_FRAMES)]
    targets = [folder / f"{chunk.start:06d}.mp4" for chunk in chunks]
    jobs: queue.SimpleQueue[tuple[range, Path]] = queue.SimpleQueue()
    for job in zip(chunks, targets, strict=True):
        jobs.put(job)
    inspections: queue.SimpleQueue[Inspection[None]] = queue.SimpleQueue()
    if inspect is not None:
        inspections.put(inspect)
    animations: list[Animations] = []
    failures: list[Exception] = []
    stop = _Stop()

    def work(url: str) -> None:
        try:
            with sync_playwright() as playwright, stop.reaching(asyncio.get_running_loop()):
                camera = Camera(playwright, url, spec, scale, clips.prepare)
                with contextlib.suppress(queue.Empty):
                    while True:
                        chunk, target = jobs.get_nowait()
                        if on_length is not None and chunk.start == frames.start:
                            on_length(camera.film_length())
                        if chunk.start > frames.start:
                            _show_moment_before(camera, chunk.start, spec)
                        _encode_chunk(camera, chunk, spec, target, stop)
                with contextlib.suppress(queue.Empty):
                    inspections.get_nowait()(camera)
                animations.append(camera.animations())
                camera.close()
        except KeyboardInterrupt:
            return
        except Exception as error:
            failures.append(error)
            stop.request()

    times = shown_moments(spec, frames)
    pictures = _clip_pictures(spec, root, scale, times, stop.check, out, on_steady)
    with serve(root, spec) as base, pictures as clips:
        url = _page_url(base, spec)
        _supervise([threading.Thread(target=work, args=(url,), daemon=True) for _ in range(workers)], stop)
        if failures:
            _await_interrupt()
            raise MotionError(str(failures[0])) from failures[0]
    if on_animations is not None:
        on_animations(joined(animations))
    return targets


@contextlib.contextmanager
def _clip_folder(cache: Path) -> Iterator[str]:
    """Folder for the clip pictures of one render. The cache around it goes too, unless another render uses it."""
    cache.mkdir(parents=True, exist_ok=True)
    try:
        with work_folder(parent=cache) as folder:
            yield str(folder)
    finally:
        with contextlib.suppress(OSError):
            cache.rmdir()
            cache.parent.rmdir()


@contextlib.contextmanager
def _clip_pictures(
    spec: MotionSpec,
    root: Path,
    scale: float,
    times: Sequence[float],
    check: Callable[[], None] = lambda: None,
    out: Path | None = None,
    on_steady: SteadyReport | None = None,
) -> Iterator[ClipPictures]:
    """Pictures of the video clips. A film without clips creates no folder and starts no ffmpeg here."""
    with contextlib.ExitStack() as folders:
        yield ClipPictures(
            spec,
            root,
            scale,
            times,
            run=lambda arguments, folder: _run([*FFMPEG, *arguments], check=check, folder=folder),
            open_folder=lambda cache: folders.enter_context(_clip_folder(cache)),
            check=check,
            out=out,
            on_steady=on_steady,
        )


def compose_score(spec: MotionSpec, root: Path, target: Path, cues: Sequence[Cue] = ()) -> Path | None:
    track = compose_track(spec, root, target, cues)
    return None if track is None else track.file


def compose_track(spec: MotionSpec, root: Path, target: Path, cues: Sequence[Cue] = ()) -> Track | None:
    """Save the sound of the film: its score, which can take the cues of the page, or the cues alone.

    One finished sound keeps the loudness that ``compose()`` gave it, unless the project chose a target. The kit mixes
    a dictionary itself, so its sum always gets a target.
    """
    warn_about_late(cues, spec.duration)
    if spec.score is None:
        return save_cue_sound(cues, spec, target)
    from reelskit.motion.score_tracks import save_mix
    from reelskit.sound.mix import write_wav

    score = load_score(root / spec.score, spec.score)
    if cues and not score.takes_cues:
        warn(f"the sounds of cue() in the film page are not heard, write compose(cues) in {spec.score} to get them")
    sound, level = score.sound(cues), spec.chosen_lufs
    try:
        if isinstance(sound, Mapping):
            return save_mix(sound, spec.duration, spec.lufs, target)
        composed = write_wav(target if level is None else target.with_stem(f"{target.stem}-composed"), sound)
    except (TypeError, ValueError) as error:
        raise ValueError(f"compose() in {spec.score} returns no usable sound: {error}") from None
    return Track(composed if level is None else level_score(composed, spec.duration, level, target), "anull")


def render(
    spec: MotionSpec,
    root: Path,
    out: Path,
    *,
    size: Size = SIZES["1080p"],
    quality: Quality = QUALITIES["standard"],
    workers: int = 6,
    span: Span | None = None,
    on_length: LengthReport | None = None,
    on_steady: SteadyReport | None = None,
    inspect: Inspection[None] | None = None,
    on_sound: SoundReport | None = None,
    on_animations: AnimationReport | None = None,
) -> Path:
    """Render the animated film, or one span of it, with its soundtrack to a social-ready MP4."""
    _require_tools()
    span = span or Span(0, spec.frames, spec.fps)
    with replacing(out) as target, work_folder() as folder:
        progress.start("sound")
        audio = compose_track(spec, root, folder / "score.wav", read_cues(spec, root))
        if on_sound is not None:
            on_sound(audio)
        progress.start("frames", len(span.frames), later=JOINING_SHARE / spec.samples)
        segments = _capture(
            spec, span.frames, root, folder, workers, size.scale, out, on_length, on_steady, inspect, on_animations
        )
        progress.start("joining", len(span.frames))
        command = [*FFMPEG, "-f", "concat", "-safe", "0", "-i", str(_segment_list(folder, segments))]
        if audio is not None:
            command += ["-ss", f"{span.start:.6f}", "-i", str(audio.file)]
            command += ["-c:a", "aac", "-b:a", "320k", "-ar", "48000"]
        picture = f"{video_filter(size.width, size.height)},{progress.FRAME_FILTER}"
        command += ["-vf", picture, *video_arguments(spec.fps, size, quality)]
        command += ["-t", f"{span.duration:.6f}", "-movflags", "+faststart", str(target)]
        _run(command)
    return out


def still(spec: MotionSpec, root: Path, second: float, out: Path, size: Size) -> Path:
    """Save one moment of the film as PNG at the output size, without motion blur."""
    _require_tools()
    from playwright.sync_api import sync_playwright

    pictures = _clip_pictures(spec, root, size.scale, [second])
    with serve(root, spec) as base, pictures as clips, sync_playwright() as playwright:
        camera = Camera(playwright, _page_url(base, spec), spec, size.scale, clips.prepare)
        picture = camera.photograph(second)
        camera.close()
    out.write_bytes(picture)
    return out


def survey[T](spec: MotionSpec, root: Path, inspect: Inspection[T]) -> T:
    """Open the page only for an inspection and return its result.

    The video clips take their place at each moment, but no picture is cut, because nobody sees the page.
    """
    _require_tools()
    from playwright.sync_api import sync_playwright

    with serve(root, spec) as base, sync_playwright() as playwright:
        camera = Camera(playwright, _page_url(base, spec), spec, cut_clips=lambda _: "")
        result = inspect(camera)
        camera.close()
    return result


def read_cues(spec: MotionSpec, root: Path) -> tuple[Cue, ...]:
    """Open the page only for the sounds that it asks for."""
    return survey(spec, root, Camera.cues)


class Sheets:
    """Draws review sheets. The browser stays open between them, and every sheet gets a new page.

    A page that is only loaded again would show the old film, because the browser keeps its files.
    """

    def __init__(self, playwright: Any) -> None:
        self._playwright = playwright
        self._server: FilmServer | None = None
        self._browser: FilmBrowser | None = None

    def _open(self, spec: MotionSpec, root: Path) -> tuple[str, FilmBrowser]:
        """Return the address of the page and the browser for it, a new one only when the film needs that."""
        if self._server is None:
            self._server = FilmServer(root, spec)
        else:
            self._server.show(root, spec)
        url = _page_url(self._server.address, spec)
        if self._browser is None or not self._browser.fits(spec):
            if self._browser is not None:
                self._browser.close()
            self._browser = FilmBrowser(self._playwright, url, spec.allow_network)
        return url, self._browser

    def _shoot(
        self, spec: MotionSpec, root: Path, times: Sequence[float], check: Callable[[], None]
    ) -> tuple[list[bytes], tuple[Cue, ...], Animations]:
        url, browser = self._open(spec, root)
        with _clip_pictures(spec, root, 1.0, times, check) as clips:
            camera = Camera(self._playwright, url, spec, cut_clips=clips.prepare, browser=browser)
            shots: list[bytes] = []
            try:
                for time_s in times:
                    check()
                    shots.append(camera.shoot(time_s))
                cues, animations = camera.cues(), camera.animations()
            except BaseException:
                with shielded(), contextlib.suppress(Exception):
                    camera.leave()
                raise
            camera.close()
        return shots, cues, animations

    def draw(
        self,
        spec: MotionSpec,
        root: Path,
        times: Sequence[float],
        out: Path,
        zones: Zones | None = None,
        *,
        columns: int = 6,
        on_animations: AnimationReport | None = None,
        check: Callable[[], None] = lambda: None,
    ) -> Path:
        """Capture chosen moments without motion blur and tile them into one review image, with ``zones`` shaded.

        The names and times of the cues stand under the pictures. ``check`` runs before each picture and can raise.
        """
        out.parent.mkdir(parents=True, exist_ok=True)
        shots, cues, animations = self._shoot(spec, root, times, check)
        if on_animations is not None:
            on_animations(animations)
        with work_folder() as folder:
            tiles = sheet_filter(len(times), zones, columns, strip_filter(cues, times, spec, folder))
            command = [*FFMPEG, "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-", "-vf", tiles, "-frames:v", "1"]
            _run([*command, str(out.absolute())], b"".join(shots), folder=folder)
        return out

    def close(self) -> None:
        """Close everything without an error of its own, because Ctrl+C can have ended the browser before."""
        with shielded():
            if self._browser is not None:
                with contextlib.suppress(Exception):
                    self._browser.close()
            if self._server is not None:
                self._server.close()


@contextlib.contextmanager
def open_sheets() -> Iterator[Sheets]:
    _require_tools()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        sheets = Sheets(playwright)
        try:
            yield sheets
        finally:
            sheets.close()


def contact_sheet(
    spec: MotionSpec,
    root: Path,
    times: list[float],
    out: Path,
    zones: Zones | None = None,
    columns: int = 6,
    on_animations: AnimationReport | None = None,
) -> Path:
    """Draw one review sheet, see ``Sheets.draw``."""
    with open_sheets() as sheets:
        return sheets.draw(spec, root, times, out, zones, columns=columns, on_animations=on_animations)
