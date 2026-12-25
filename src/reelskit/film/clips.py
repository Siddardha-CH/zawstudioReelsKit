from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelskit.delivery.video_input import video_input
from reelskit.film.soundtrack import SAMPLE_RATE, Track, prepare, save_sound
from reelskit.film.spec import Audio, Clip, FilmSpec, Scene
from reelskit.standards import HD_MIN_WIDTH, HDR_PEAK_NITS, HDR_WHITE_NITS, SD_MAX_LINES

HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})
WIDE_PRIMARIES = frozenset({"bt2020", "smpte431", "smpte432"})
COLOR_FILTERS = ("zscale", "tonemap")
PROGRAMS = ("ffmpeg", "ffprobe")
SEEK_MARGIN_S = 1.0
FRAME_SHIFT = 0.2
MEASURABLE_S = 0.5
_UNSTATED = frozenset({"unknown", "unspecified", "reserved"})
_ENTRIES = (
    "stream=codec_type,width,height,color_space,color_transfer,color_primaries,start_time,duration"
    ":stream_disposition=attached_pic:format=start_time,duration"
)


@dataclass(frozen=True, slots=True)
class Source:
    """Facts about a video file. A color tag is None when the file does not state it."""

    file: Path
    size: tuple[int, int]
    duration: float
    matrix: str | None = None
    primaries: str | None = None
    transfer: str | None = None
    has_sound: bool = False

    @property
    def is_hdr(self) -> bool:
        return self.transfer in HDR_TRANSFERS

    @property
    def has_wide_colors(self) -> bool:
        return self.is_hdr or self.primaries in WIDE_PRIMARIES


@dataclass(frozen=True, slots=True)
class Part:
    """The part of a video that one scene shows, with the frames of the film that it fills."""

    clip: Clip
    source: Source
    frames: range


def _ask(file: Path, *arguments: str) -> str:
    command = ["ffprobe", "-v", "error", *arguments, *video_input(file)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise ValueError(f"cannot read {file.name}, it is damaged, not fully copied or not a video")
    return result.stdout


def _last_moment(file: Path) -> float:
    """Return the time of the last frame. Browsers record WebM files that do not store their length."""
    lines = _ask(file, "-select_streams", "V:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0").split()
    return max((float(line.strip(",")) for line in lines if line[0].isdigit()), default=0)


def _duration(file: Path, picture: dict[str, Any], container: dict[str, Any]) -> float:
    """Return how long the picture lasts after the start of the file, because the sound can be longer."""
    start = float(container.get("start_time", 0))
    if "duration" in picture:
        return float(picture.get("start_time", start)) + float(picture["duration"]) - start
    return float(container["duration"]) if "duration" in container else _last_moment(file) - start


def _stated(tag: str | None) -> str | None:
    return None if tag in _UNSTATED else tag


def read_source(file: Path) -> Source:
    answer = json.loads(_ask(file, "-show_entries", _ENTRIES, "-of", "json"))
    streams = answer["streams"]
    pictures = [item for item in streams if item["codec_type"] == "video" and not item["disposition"]["attached_pic"]]
    if not pictures:
        raise ValueError(f"{file.name} has no picture, it is not a video")
    picture = pictures[0]
    return Source(
        file,
        size=(picture["width"], picture["height"]),
        duration=_duration(file, picture, answer["format"]),
        matrix=_stated(picture.get("color_space")),
        primaries=_stated(picture.get("color_primaries")),
        transfer=_stated(picture.get("color_transfer")),
        has_sound=any(item["codec_type"] == "audio" for item in streams),
    )


def read_parts(spec: FilmSpec, root: Path) -> list[Part]:
    """Read the video of every scene with a clip."""
    parts = [(scene.clip, scene.frames(spec.fps)) for scene in spec.scenes if scene.clip is not None]
    if parts and shutil.which("ffprobe") is None:
        raise RuntimeError("ffprobe was not found in PATH, a film with clips needs it")
    return [Part(clip, read_source((root / clip.file).resolve()), frames) for clip, frames in parts]


def _opened_at(clip: Clip) -> float:
    """Return where reading starts, a moment early or at the beginning.

    After a jump to a key frame some files cannot show the pictures just before it. AVI files need no jump near 0.
    """
    return clip.from_s - SEEK_MARGIN_S if clip.from_s > 2 * SEEK_MARGIN_S else 0


def inputs(parts: Sequence[Part]) -> list[str]:
    """Open each video a moment before its part. The files stay in their places, because a filter cannot open them."""
    arguments: list[str] = []
    for part in parts:
        if start := _opened_at(part.clip):
            arguments += ["-noaccurate_seek", "-ss", f"{start:.6f}"]
        arguments += video_input(part.source.file)
    return arguments


def _timing(part: Part, fps: int) -> list[str]:
    """Fill every frame of the scene, and hold the last picture when the video ends a moment too early.

    The shift by a fifth of a frame keeps the choice of pictures even where a file rounds its times, as MKV does.
    """
    shift = FRAME_SHIFT / fps - (part.clip.from_s - _opened_at(part.clip))
    return [
        f"setpts=PTS{shift:+.6f}/TB",
        f"fps={fps}:start_time=0",
        "tpad=stop=-1:stop_mode=clone",
        f"trim=end_frame={len(part.frames)}",
        f"setpts=PTS+{part.frames.start}",
    ]


def _color_tags(source: Source) -> list[str]:
    """Add the tags that a file leaves out, as players do: BT.2020 for HDR, BT.601 for a small picture, else BT.709."""
    wide = source.is_hdr or source.primaries == "bt2020"
    lines, width = sorted(source.size)
    small = lines <= SD_MAX_LINES and width < HD_MIN_WIDTH
    guesses = (
        ("colorspace", source.matrix, "bt2020nc" if wide else "smpte170m" if small else "bt709"),
        ("color_primaries", source.primaries, "bt2020" if wide else "bt709"),
        ("color_trc", source.transfer, "bt709"),
    )
    missing = [f"{name}={guess}" for name, tag, guess in guesses if tag is None]
    return [f"setparams={':'.join(missing)}"] if missing else []


def _colors(source: Source) -> list[str]:
    """Convert to the BT.709 colors of the film. Tone mapping darkens only the highlights of an HDR video."""
    if not source.has_wide_colors:
        return ["format=rgb24"]
    linear = ["format=yuv444p10le", f"zscale=t=linear:npl={HDR_WHITE_NITS}", "format=gbrpf32le", "zscale=p=bt709"]
    mapping = [f"tonemap=mobius:peak={HDR_PEAK_NITS / HDR_WHITE_NITS:.4f}"] if source.is_hdr else []
    return [*linear, *mapping, "zscale=t=bt709:r=full", "format=gbrp", "format=rgb24"]


def _fit(fit: str, size: tuple[int, int]) -> list[str]:
    """Scale to the whole frame and cut off the rest, or show the whole picture inside the frame."""
    width, height = size
    side = "max" if fit == "cover" else "min"
    scaled = f"w={side}({width}\\,round({height}*dar)):h={side}({height}\\,round({width}/dar))"
    scale = f"scale={scaled}:flags=bicubic+accurate_rnd+full_chroma_int"
    return [scale, f"crop={width}:{height}"] if fit == "cover" else [scale]


def chains(parts: Sequence[Part], first_input: int, size: tuple[int, int], fps: int) -> list[str]:
    """Return the filters that turn each video into RGB pictures at the size, frame rate and time of its scene."""
    return [
        f"[{first_input + index}:V:0]"
        + ",".join(
            [
                *_timing(part, fps),
                *_color_tags(part.source),
                *_fit(part.clip.fit, size),
                *_colors(part.source),
            ]
        )
        + f"[clip{index}]"
        for index, part in enumerate(parts)
    ]


def layers(parts: Sequence[Part]) -> list[str]:
    """Return the filters that paint the videos in the middle of the frame."""
    return [f"[clip{index}]overlay=x=(W-w)/2:y=(H-h)/2:eof_action=pass:format=rgb" for index, _ in enumerate(parts)]


def _sound_track(part: Part, fps: int, lufs: float, out: Path) -> Track:
    """Cut the sound of a clip, bring it to the target and move it to the start of its scene.

    Loudness is measured in blocks of 0.4 s, so the sound of a shorter scene is filled up with silence.
    """
    length = len(part.frames) / fps
    whole = max(length, MEASURABLE_S)
    filters = f"aresample={SAMPLE_RATE}:async=1:first_pts=0,aformat=channel_layouts=stereo,apad=whole_dur={whole:.6f}"
    cut = ["-ss", f"{part.clip.from_s:.6f}", "-t", f"{length:.6f}", *video_input(part.source.file)]
    save_sound([*cut, "-map", "0:a:0", "-af", filters], out)
    try:
        track = prepare(Audio(out.name, volume=part.clip.volume), out.parent, whole, lufs)
    except ValueError as error:
        raise ValueError(f"the used part of {part.source.file.name} is silent, set its volume to 0") from error
    return Track(track.file, f"{track.filters},adelay={round(part.frames.start / fps * SAMPLE_RATE)}S:all=1")


def sound_tracks(parts: Sequence[Part], fps: int, lufs: float, folder: Path) -> list[Track]:
    """Prepare the sound of every clip that is not muted. The volume lowers it below the target."""
    audible = [part for part in parts if part.clip.volume and part.frames]
    return [_sound_track(part, fps, lufs, folder / f"clip{index}.wav") for index, part in enumerate(audible)]


def _missing_programs() -> list[str]:
    return [name for name in PROGRAMS if shutil.which(name) is None]


def _missing_filters() -> list[str]:
    command = ["ffmpeg", "-hide_banner", "-filters"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return [name for name in COLOR_FILTERS if f" {name} " not in result.stdout]


def _source_problems(scene: Scene, clip: Clip, source: Source, fps: int) -> list[str]:
    """Compare a scene with its video. One frame may be missing, because a file rarely ends at a full second."""
    problems: list[str] = []
    length, left = scene.end - scene.start, max(source.duration - clip.from_s, 0)
    if round((length - left) * fps, 6) > 1:
        problems.append(
            f"the clip {clip.file} is shorter than its scene: {left:.2f} s are left after from_s {clip.from_s:g}, "
            f"the scene lasts {length:g} s. Shorten the scene, lower from_s or use a longer clip"
        )
    if clip.volume and not source.has_sound:
        problems.append(f"the clip {clip.file} has no sound, set its volume to 0")
    if source.has_wide_colors and (missing := _missing_filters()):
        problems.append(
            f"the clip {clip.file} has HDR or wide colors, and this ffmpeg has no {' and '.join(missing)} to convert "
            "them. Install a full build of ffmpeg or save the clip with BT.709 colors"
        )
    return problems


def clip_problems(spec: FilmSpec, root: Path) -> list[str]:
    """Return what stops a clip from filling its scene. Without ffmpeg only the presence of the files is checked."""
    problems: list[str] = []
    can_read = not _missing_programs()
    for index, scene in enumerate(spec.scenes, start=1):
        if scene.clip is None:
            continue
        found: list[str] = []
        file = root / scene.clip.file
        if not file.is_file():
            found = [f"missing clip file: {scene.clip.file} (put it in work/assets/video)"]
        elif can_read:
            try:
                found = _source_problems(scene, scene.clip, read_source(file), spec.fps)
            except ValueError as error:
                found = [str(error)]
        problems += [f"scene {index}: {problem}" for problem in found]
    return problems


def clip_notes(spec: FilmSpec) -> list[str]:
    """Say what ``clip_problems`` could not check."""
    missing = _missing_programs() if any(scene.clip for scene in spec.scenes) else []
    if not missing:
        return []
    return [f"{' and '.join(missing)} not found in PATH, so the length, sound and colors of the clips were not checked"]
