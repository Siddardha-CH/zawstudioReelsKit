"""Measures the light, the sharpness, the shake and the sound of a scene with ffmpeg."""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass
from statistics import median

from reelskit.delivery.camera_shake import FILTERS, camera_shake
from reelskit.delivery.recording import Recording, picture_colors
from reelskit.delivery.runner import run_ffmpeg
from reelskit.delivery.scenes import Scene
from reelskit.delivery.video_input import video_input
from reelskit.sound.bands import Bands, measure_bands
from reelskit.work_folder import work_folder

SAMPLE_S = 20.0
EARLIER_S = 0.001
LOOKS_PER_S, MOST_LOOKS = 2, 12
SHORT_SIDE, LONGEST_SIDE = 1080, 3840
FULL_LIGHT = 255
LOOKS = "looks.txt"
_VALUE = re.compile(r"^lavfi\.(?:signalstats\.)?(YLOW|YHIGH|blur)=(\S+)$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Measures:
    """Facts about a scene. ``dark`` and ``bright`` are the light of its darkest and its brightest tenth in percent.

    ``edge`` is the width of the clearest edges in pixels, in a picture whose shorter side has 1080, or None when the
    picture has no edges. ``shake`` is in percent of the picture, or None when it has nothing to follow.
    """

    dark: float
    bright: float
    edge: float | None
    shake: float | None
    sound: Bands | None


def _measured_size(size: tuple[int, int]) -> tuple[int, int]:
    share = min(SHORT_SIDE / min(size), LONGEST_SIDE / max(size))
    return max(2, round(size[0] * share / 2) * 2), max(2, round(size[1] * share / 2) * 2)


def _look_filters(recording: Recording, length: float) -> str:
    """Measure a few pictures, at least one of a very short scene.

    They get a little blur first, because noise makes a picture look sharper than it is.
    """
    width, height = _measured_size(recording.size)
    rate = min(LOOKS_PER_S, MOST_LOOKS / length)
    return ",".join(
        [
            *(f"fps={rate:.4f}:round=up", f"scale={width}:{height}", *picture_colors(recording)),
            *("scale=out_range=full", "format=yuv420p", "signalstats", "gblur=sigma=2"),
            *("blurdetect=block_width=32:block_height=32:block_pct=10", f"metadata=print:file={LOOKS}"),
        ]
    )


def _measure_picture(recording: Recording, start: float, length: float) -> tuple[bytes, dict[str, list[float]]]:
    """Return the lines for the shake and the values of every measured picture.

    The results have a limit too, because the last picture of a screen recording can stay for minutes.
    A picture without edges has no width of edges, which ffmpeg writes as nan or, on Linux, as -nan.
    """
    limit = ("-t", f"{length:.3f}")
    source = ("-ss", f"{start:.3f}", *limit, *video_input(recording.file.resolve()))
    graph = f"[0:V:0]split[motion][still];[motion]{FILTERS}[lines];[still]{_look_filters(recording, length)}[looks]"
    results = ("-map", "[lines]", *limit, "-f", "rawvideo", "-", "-map", "[looks]", *limit, "-f", "null", "-")
    with work_folder("reels-scene-") as folder:
        lines = run_ffmpeg(*source, "-filter_complex", graph, *results, folder=folder)
        printed = (folder / LOOKS).read_text(encoding="utf-8")
    values: dict[str, list[float]] = {"YLOW": [], "YHIGH": [], "blur": []}
    for name, value in _VALUE.findall(printed):
        if "nan" not in value:
            values[name].append(float(value))
    return lines, values


def _samples(scene: Scene) -> list[tuple[float, float]]:
    """Return the middle of a long scene, and its start for a screen recording that holds one picture for minutes.

    A sample begins a little earlier, because the times of a scene are rounded, and so it also ends before the next one.
    """
    length = min(scene.end - scene.start, SAMPLE_S)
    middle = scene.start + (scene.end - scene.start - length) / 2
    return [(max(start - EARLIER_S, 0), length) for start in dict.fromkeys((middle, scene.start))]


def _sound(recording: Recording, start: float, length: float) -> Bands | None:
    with suppress(RuntimeError):
        return measure_bands(recording.file, start, length) if recording.channels else None
    return None


def measure_scene(recording: Recording, scene: Scene) -> Measures | None:
    """Return the usual values of a scene, or None when ffmpeg cannot read its pictures."""
    for start, length in _samples(scene):
        try:
            lines, values = _measure_picture(recording, start, length)
        except RuntimeError:
            continue
        if lights := values["YLOW"]:
            edges = values["blur"] if len(values["blur"]) * 2 > len(lights) else []
            return Measures(
                dark=100 * median(lights) / FULL_LIGHT,
                bright=100 * median(values["YHIGH"]) / FULL_LIGHT,
                edge=median(edges) if edges else None,
                shake=camera_shake(lines),
                sound=_sound(recording, start, length),
            )
    return None
