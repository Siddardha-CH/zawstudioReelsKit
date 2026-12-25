from __future__ import annotations

import shutil
import subprocess
import tempfile
from math import ceil
from pathlib import Path

from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import QUALITIES, SIZES, Quality, Size
from reelskit.delivery.timing import Span
from reelskit.film.soundtrack import Track, prepare, tone
from reelskit.film.spec import FilmSpec, Scene

LOGO_FILE = "logo.png"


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
    """Show a layer from ``start`` up to, not including, ``end``, in frames that no rounding of seconds can shift."""
    first, after = (ceil(round(second * fps, 6)) for second in (scene.start, scene.end))
    return f"gte(n\\,{first})*lt(n\\,{after})"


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


def _picture(spec: FilmSpec, finish: str) -> list[str]:
    """Draw in RGB, because the drawing filters of ffmpeg convert hex colors to YUV with BT.601, not BT.709."""
    width, height = spec.size
    canvas = f"color=c={_color(spec.background)}:s={width}x{height}:r={spec.fps}:d={spec.duration_s:g},format=rgb24[v0]"
    layers = _scene_layers(spec)
    chain = [f"[v{index}]{layer}[v{index + 1}]" for index, layer in enumerate(layers)]
    return [canvas, *_logo_sources(spec), *chain, f"[v{len(layers)}]{finish}[vout]"]


def build_filter_graph(spec: FilmSpec, track: Track | None = None) -> str:
    if track is None:
        sound = tone(spec.duration_s, spec.audio_lufs)
    else:
        sound = [f"[{0 if spec.logo is None else 1}:a:0]{track.filters}[aout]"]
    return ";".join([*_picture(spec, video_filter(*spec.size)), *sound])


def _start_command(spec: FilmSpec) -> list[str]:
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if spec.logo is not None:
        command += ["-framerate", str(spec.fps), "-loop", "1", "-i", LOGO_FILE]
    return command


def build_command(
    spec: FilmSpec,
    out: Path,
    size: Size = SIZES["1080p"],
    quality: Quality = QUALITIES["standard"],
    span: Span | None = None,
    track: Track | None = None,
) -> list[str]:
    """Build the render command. A span is cut after the filters, so its sound is as loud as in the whole film."""
    spec = spec.scaled(size.scale)
    command = _start_command(spec)
    if track is not None:
        command += ["-i", str(track.file)]
    command += ["-filter_complex", build_filter_graph(spec, track), "-map", "[vout]", "-map", "[aout]"]
    command += video_arguments(spec.fps, size, quality)
    command += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    command += ["-ss", f"{span.start:.6f}", "-t", f"{span.duration:.6f}"] if span else ["-t", f"{spec.duration_s:g}"]
    return [*command, "-movflags", "+faststart", str(out)]


def build_still_command(spec: FilmSpec, frame: Span, out: Path, size: Size) -> list[str]:
    spec = spec.scaled(size.scale)
    command = [*_start_command(spec), "-filter_complex", ";".join(_picture(spec, "format=rgb24")), "-map", "[vout]"]
    return [*command, "-ss", f"{frame.start:.6f}", "-frames:v", "1", "-update", "1", str(out)]


def _save_logo(source: Path, folder: Path) -> None:
    """Save the logo as PNG. ffmpeg would repeat a damaged file for ever and cannot repeat a GIF at all."""
    shutil.copyfile(source, folder / "logo")
    command = ["ffmpeg", "-loglevel", "error", "-i", "logo", "-frames:v", "1", LOGO_FILE]
    result = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    if result.returncode != 0 or not (folder / LOGO_FILE).is_file():
        raise ValueError(f"cannot read the logo {source.name}, save it as PNG")


def _collect_inputs(spec: FilmSpec, root: Path, folder: Path) -> None:
    """Copy inputs under plain names, because ffmpeg filters cannot take Windows drive paths."""
    for source, name in spec.fonts.items():
        shutil.copyfile(root / source, folder / name)
    if spec.logo is not None:
        _save_logo(root / spec.logo, folder)
    for scene_index, scene in enumerate(spec.scenes):
        for line_index, line in enumerate(line for block in scene.blocks for line in block.lines):
            (folder / _line_file(scene_index, line_index)).write_text(line, encoding="utf-8")


def render(spec: FilmSpec, root: Path, out: Path, size: Size, quality: Quality, span: Span | None = None) -> Path:
    track = prepare(spec.audio, root, spec.duration_s, spec.audio_lufs) if spec.audio else None
    with replacing(out) as target:
        _run(spec, root, build_command(spec, target, size, quality, span, track), target)
    return out.resolve()


def still(spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path:
    """Save one frame of the film as PNG, without video compression."""
    return _run(spec, root, build_still_command(spec, frame, out.resolve(), size), out.resolve())


def _run(spec: FilmSpec, root: Path, command: list[str], out: Path) -> Path:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="reels-render-") as temporary:
        folder = Path(temporary)
        _collect_inputs(spec, root, folder)
        result = subprocess.run(
            command,
            cwd=folder,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-600:]}")
    return out
