"""Facts about a recording that decide the size, frame rate and sound of a clip made from it."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from reelskit.delivery.frame_rate import RATE_ENTRIES, changing_rate
from reelskit.delivery.video_input import video_input
from reelskit.film.clips import Source, color_problems, read_source, video_colors

RATES = (
    *(Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30)),
    *(Fraction(50), Fraction(60000, 1001), Fraction(60)),
)
SAME_RATE = Fraction(1, 100)
_ENTRIES = (
    f"stream=codec_type,width,height,channels,sample_aspect_ratio,{RATE_ENTRIES}"
    ":stream_disposition=attached_pic:stream_side_data=rotation:format=format_name"
)


@dataclass(frozen=True, slots=True)
class Recording:
    """A video file. ``size`` is its picture as a player shows it, ``channels`` is 0 for a file without sound."""

    source: Source
    size: tuple[int, int]
    rate: Fraction
    channels: int

    @property
    def file(self) -> Path:
        return self.source.file

    @property
    def duration(self) -> float:
        return self.source.duration


def _ratio(text: object, separator: str) -> Fraction:
    """Read a pair of numbers such as ``30000/1001``. A file that does not state it gives ``0:1`` or nothing."""
    first, _, second = str(text).partition(separator)
    return Fraction(int(first), int(second)) if first.isdigit() and second.isdigit() and int(second) else Fraction(0)


def usual_rate(measured: Fraction) -> Fraction:
    """Return the frame rate for a clip. Phones save changing rates, so the average is rarely a usual one."""
    if not measured:
        return Fraction(30)
    nearest = min(RATES, key=lambda rate: abs(rate - measured))
    if abs(nearest - measured) <= measured * SAME_RATE:
        return nearest
    return next((rate for rate in RATES if rate >= measured), RATES[-1])


def _shown_size(picture: dict[str, Any]) -> tuple[int, int]:
    """Return the size with square pixels, turned like the picture of a phone that was held upright."""
    pixel = _ratio(picture.get("sample_aspect_ratio"), ":") or Fraction(1)
    width, height = max(1, round(picture["width"] * pixel)), int(picture["height"])
    turned = any(abs(round(float(item.get("rotation", 0)))) % 180 == 90 for item in picture.get("side_data_list", ()))
    return (height, width) if turned else (width, height)


def _frame_rate(file: Path, picture: dict[str, Any], container: str) -> Fraction:
    """Read the rate that a changing one has most often, because its pauses lower the average."""
    changing = changing_rate(file, picture, container)
    return usual_rate(Fraction(changing) if changing else _ratio(picture["avg_frame_rate"], "/"))


def _facts(file: Path) -> tuple[str, list[dict[str, Any]]]:
    """Return the name of the container and the streams without cover pictures."""
    command = ["ffprobe", "-v", "error", "-show_entries", _ENTRIES, "-of", "json", *video_input(file)]
    result = subprocess.run(command, capture_output=True, check=True)
    facts = json.loads(result.stdout)
    streams = [stream for stream in facts["streams"] if not stream["disposition"]["attached_pic"]]
    return facts["format"]["format_name"], streams


def read_recording(file: Path) -> Recording:
    source = read_source(file)
    container, streams = _facts(file)
    picture = next(stream for stream in streams if stream["codec_type"] == "video")
    sounds = [stream for stream in streams if stream["codec_type"] == "audio"]
    channels = int(sounds[0].get("channels", 0)) if sounds else 0
    return Recording(source, _shown_size(picture), _frame_rate(file, picture, container), channels)


def file_tags(file: Path) -> dict[str, str]:
    """Return the comment and the description in a video file, or nothing for a file that is not a video."""
    entries = "format_tags=comment,description"
    command = ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", *video_input(file)]
    result = subprocess.run(command, capture_output=True, check=False)
    tags: dict[str, str] = json.loads(result.stdout or b"{}").get("format", {}).get("tags", {})
    return tags


def picture_colors(recording: Recording) -> list[str]:
    """Return the filters that show a recording in usual colors. An ffmpeg that cannot convert HDR shows it pale."""
    return [] if color_problems(recording.file.name, recording.source) else video_colors(recording.source)


def file_comment(file: Path) -> str:
    return file_tags(file).get("comment", "")


def same_shape(sizes: Iterable[tuple[int, int]], tolerance: float) -> bool:
    shapes = [width / height for width, height in sizes]
    return max(shapes) <= min(shapes) * (1 + tolerance)
