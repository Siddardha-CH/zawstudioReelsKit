from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from itertools import accumulate
from pathlib import Path

from reelskit import progress
from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import QUALITIES, SIZES, Quality, Size
from reelskit.delivery.timing import Span
from reelskit.delivery.video_input import sound_input
from reelskit.film import clips
from reelskit.film.captions import CaptionScene, caption_layers, with_captions
from reelskit.film.clip_fill import image_file
from reelskit.film.clips import Part
from reelskit.film.ducking import VOICE_LUFS, film_sound
from reelskit.film.soundtrack import SoundReport, Track, mix, tone
from reelskit.film.spec import FilmSpec, Scene
from reelskit.film.tracks import film_mix

BOX_WORK = 2
LOGO_FILE = "logo.png"
GRAPH_FILE = "graph.txt"
MAX_GRAPH_LENGTH = 30_000 if os.name == "nt" else 120_000


def _color(value: str) -> str:
    return "0x" + value.removeprefix("#")


def _line_file(scene_index: int, line_index: int) -> str:
    return f"scene{scene_index}_line{line_index}.txt"


def _logo_sources(spec: FilmSpec) -> list[str]:
    logos = [(index, scene.logo) for index, scene in enumerate(spec.scenes) if scene.logo is not None]
    if not logos:
        return []
    if spec.logo is None:
        raise ValueError("scenes use a logo, but the film has no logo file")
    outputs = "".join(f"[src{index}]" for index in range(len(logos)))
    scaled = [f"[src{k}]scale={logo.w}:-1,format=rgba[lg{index}]" for k, (index, logo) in enumerate(logos)]
    return [f"[0:v]split={len(logos)}{outputs}", *scaled]


def _visible(scene: Scene, fps: int) -> str:
    frames = scene.frames(fps)
    return f"gte(n\\,{frames.start})*lt(n\\,{frames.stop})"


def _fade_in(scene: Scene, fps: int) -> str:
    """Fade the text in from transparent. A fade of at most one frame would only hide that frame, so it is skipped."""
    if scene.fade_s * fps <= 1:
        return ""
    return f":alpha=clip((t-{scene.start:g})/{scene.fade_s:g}\\,0\\,1)"


def _scene_layers(spec: FilmSpec) -> list[str]:
    """Return the drawing filters in paint order, without their input and output labels."""
    layers: list[str] = []
    for index, scene in enumerate(spec.scenes):
        enable = _visible(scene, spec.fps)
        if isinstance(scene, CaptionScene):
            files = [_line_file(index, line_index) for line_index in range(len(scene.lines))]
            layers += caption_layers(scene, spec.fonts[scene.font or spec.font], files, enable)
            continue
        for box in scene.boxes:
            layers.append(
                f"drawbox=x={box.x}:y={box.y}:w={box.w}:h={box.h}:color={_color(box.color)}:t=fill:enable={enable}"
            )
        if scene.logo is not None:
            layers.append(f"[lg{index}]overlay=x={scene.logo.x}:y={scene.logo.y}:enable={enable}:format=rgb")
        lines = [(block, y) for block in scene.blocks for y in block.line_tops]
        for line_index, (block, y) in enumerate(lines):
            layers.append(
                f"drawtext=fontfile={spec.fonts[block.font or spec.font]}:textfile={_line_file(index, line_index)}"
                f":expansion=none:fontsize={block.size}:fontcolor={_color(block.color)}"
                f":x={block.drawn_left(spec.size[0])}:y={y}{_fade_in(block, spec.fps)}"
                f":enable={_visible(block, spec.fps)}"
            )
    return layers


def _logo_inputs(spec: FilmSpec) -> int:
    return 0 if spec.logo is None else 1


def _picture(spec: FilmSpec, finish: str, parts: Sequence[Part]) -> list[str]:
    """Draw in RGB, because the drawing filters of ffmpeg convert hex colors to YUV with BT.601, not BT.709.

    The clips come first, so the texts of every scene stay on top.
    """
    width, height = spec.size
    canvas = f"color=c={_color(spec.background)}:s={width}x{height}:r={spec.fps}:d={spec.duration_s:g},format=rgb24[v0]"
    parts = clips.scaled(parts, spec) if parts else ()
    layers = [*clips.layers(parts), *_scene_layers(spec)]
    videos = clips.chains(parts, _logo_inputs(spec), spec.size, spec.fps)
    chain = [f"[v{index}]{layer}[v{index + 1}]" for index, layer in enumerate(layers)]
    return [canvas, *_logo_sources(spec), *videos, *chain, f"[v{len(layers)}]{finish}[vout]"]


def build_filter_graph(spec: FilmSpec, track: Track | None = None, parts: Sequence[Part] = ()) -> str:
    if track is None:
        sound = tone(spec.duration_s, spec.lufs)
    else:
        sound = [f"[{_logo_inputs(spec) + len(parts)}:a:0]{track.filters}[aout]"]
    return ";".join([*_picture(spec, f"{video_filter(*spec.size)},{progress.FRAME_FILTER}", parts), *sound])


def _start_command(spec: FilmSpec, parts: Sequence[Part]) -> list[str]:
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if spec.logo is not None:
        command += ["-framerate", str(spec.fps), "-loop", "1", "-i", LOGO_FILE]
    return command + clips.inputs(parts)


def build_command(
    spec: FilmSpec,
    out: Path,
    size: Size = SIZES["1080p"],
    quality: Quality = QUALITIES["standard"],
    span: Span | None = None,
    track: Track | None = None,
    parts: Sequence[Part] = (),
) -> list[str]:
    """Build the render command. A span is cut after the filters, so its sound is as loud as in the whole film.

    The film gets no metadata of its clips, because a cut clip would pass on its mark and a phone the place of a video.
    """
    spec = spec.scaled(size.scale)
    command = _start_command(spec, parts)
    if track is not None:
        command += sound_input(track.file)
    command += ["-filter_complex", build_filter_graph(spec, track, parts), "-map", "[vout]", "-map", "[aout]"]
    command += video_arguments(spec.fps, size, quality)
    command += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    command += ["-ss", f"{span.start:.6f}", "-t", f"{span.duration:.6f}"] if span else ["-t", f"{spec.duration_s:g}"]
    return [*command, "-map_metadata", "-1", "-movflags", "+faststart", str(out)]


def build_still_command(spec: FilmSpec, frame: Span, out: Path, size: Size, parts: Sequence[Part] = ()) -> list[str]:
    spec = spec.scaled(size.scale)
    graph = ";".join(_picture(spec, "format=rgb24", parts))
    command = [*_start_command(spec, parts), "-filter_complex", graph, "-map", "[vout]"]
    return [*command, "-ss", f"{frame.start:.6f}", "-frames:v", "1", "-update", "1", str(out)]


def build_stills_command(spec: FilmSpec, frames: list[int], folder: Path, parts: Sequence[Part] = ()) -> list[str]:
    """Build one command for all frames, because each start of ffmpeg draws the film from its beginning."""
    chosen = "+".join(f"eq(n\\,{frame})" for frame in frames)
    graph = ";".join(_picture(spec, f"select={chosen},format=rgb24", parts))
    command = [*_start_command(spec, parts), "-filter_complex", graph, "-map", "[vout]", "-fps_mode", "passthrough"]
    return [*command, "-frames:v", str(len(frames)), str(folder).replace("%", "%%") + "/%06d.png"]


def _save_picture(source: Path, out: Path, name: str) -> None:
    """Save a logo or fill image as PNG. ffmpeg would repeat a damaged file for ever and cannot repeat a GIF at all."""
    shutil.copyfile(source, out.with_suffix(""))
    command = ["ffmpeg", "-loglevel", "error", "-i", out.stem, "-frames:v", "1", out.name]
    result = subprocess.run(command, cwd=out.parent, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    if result.returncode != 0 or not out.is_file():
        raise ValueError(f"cannot read the {name} {source.name}, save it as PNG")


def _collect_inputs(spec: FilmSpec, root: Path, folder: Path, parts: Sequence[Part]) -> None:
    """Copy inputs under plain names, because ffmpeg filters cannot take Windows drive paths."""
    for source, name in spec.fonts.items():
        shutil.copyfile(root / source, folder / name)
    if spec.logo is not None:
        _save_picture(root / spec.logo, folder / LOGO_FILE, "logo")
    for number, clip in enumerate(scene.clip for scene in spec.scenes if scene.clip):
        if clip.fill_image is not None:
            _save_picture(root / clip.fill_image, folder / image_file(number), "fill image")
    for scene_index, scene in enumerate(spec.scenes):
        for line_index, line in enumerate(line for block in scene.blocks for line in block.lines):
            (folder / _line_file(scene_index, line_index)).write_text(line, encoding="utf-8")
    clips.save_moves(parts, folder)


@contextmanager
def soundtrack(spec: FilmSpec, root: Path, parts: Sequence[Part]) -> Iterator[Track | None]:
    """Yield the own sound of the film mixed with the sound of the clips. A film without both gets the plain tone."""
    if spec.tracks:
        with tempfile.TemporaryDirectory(prefix="reels-tracks-") as temporary:
            folder = Path(temporary)
            videos = clips.sound_tracks(parts, spec.fps, VOICE_LUFS, folder)
            yield film_mix(spec, root, videos, folder)
        return
    with film_sound(spec, root) as own, tempfile.TemporaryDirectory(prefix="reels-sound-") as temporary:
        folder = Path(temporary)
        if videos := clips.sound_tracks(parts, spec.fps, spec.lufs, folder):
            tracks = [own, *videos] if own else videos
            yield mix(tracks, spec.duration_s, spec.expected_lufs, folder / "mix.wav")
        else:
            yield own


def _work(spec: FilmSpec, frames: range) -> list[float]:
    """Add up the work of the frames. A box as large as the picture takes about twice as long as the rest of a frame."""
    picture = spec.size[0] * spec.size[1]
    drawn = ((scene.frames(spec.fps), scene.boxes) for scene in spec.scenes if scene.boxes)
    boxes = [(shown, sum(box.w * box.h for box in found) / picture) for shown, found in drawn]
    shares = (sum(share for shown, share in boxes if frame in shown) for frame in frames)
    return list(accumulate((1 + BOX_WORK * share for share in shares), initial=0.0))


def _read_parts(spec: FilmSpec, root: Path) -> list[Part]:
    return clips.steadied(clips.read_parts(spec, root), root, spec.fps)


def render(
    spec: FilmSpec,
    root: Path,
    out: Path,
    size: Size,
    quality: Quality,
    span: Span | None = None,
    on_sound: SoundReport | None = None,
) -> Path:
    spec = with_captions(spec, root)
    parts = _read_parts(spec, root)
    with soundtrack(spec, root, parts) as track, replacing(out) as target:
        if on_sound is not None:
            on_sound(track)
        frames = span.frames if span else range(round(spec.duration_s * spec.fps))
        progress.start("frames", len(frames), work=_work(spec, frames).__getitem__)
        command = build_command(spec, target, size, quality, span, track, parts)
        _run(spec, root, command, target, parts, frames.start)
    return out.resolve()


def still(spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path:
    """Save one frame of the film as PNG, without video compression."""
    spec = with_captions(spec, root)
    parts = _read_parts(spec, root)
    command = build_still_command(spec, frame, out.resolve(), size, parts)
    return _run(spec, root, command, out.resolve(), parts)


def _with_graph_file(command: list[str], folder: Path) -> list[str]:
    """Move a long filter graph to a file, because a system limits the length of a command. It needs ffmpeg 7."""
    index = command.index("-filter_complex")
    before, graph, after = command[:index], command[index + 1], command[index + 2 :]
    if len(graph) <= MAX_GRAPH_LENGTH:
        return command
    (folder / GRAPH_FILE).write_text(graph, encoding="utf-8")
    return [*before, "-/filter_complex", GRAPH_FILE, *after]


def stills(spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]:
    """Save chosen frames, sorted and without duplicates, as PNG files of the layout size."""
    spec, folder = with_captions(spec, root), folder.resolve()
    parts = _read_parts(spec, root)
    _run(spec, root, build_stills_command(spec, frames, folder, parts), folder, parts)
    return sorted(folder.glob("*.png"))


def _run(
    spec: FilmSpec, root: Path, command: list[str], out: Path, parts: Sequence[Part], first_frame: int = 0
) -> Path:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH")
    out.parent.mkdir(parents=True, exist_ok=True)
    counted = progress.read_frames(first=first_frame)
    with tempfile.TemporaryDirectory(prefix="reels-render-") as temporary, counted as output:
        folder = Path(temporary)
        _collect_inputs(spec, root, folder, parts)
        result = subprocess.run(
            _with_graph_file(command, folder),
            cwd=folder,
            stdout=output,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-600:]}")
    return out
