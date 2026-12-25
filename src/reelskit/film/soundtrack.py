from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from math import isinf
from pathlib import Path

from reelskit.film.spec import Audio
from reelskit.sound.loudness import analyse, loudnorm, loudnorm_after


@dataclass(frozen=True, slots=True)
class Track:
    """Audio file with the filters that cut, fade and level it for one film."""

    file: Path
    filters: str


def tone(duration: float, lufs: float) -> list[str]:
    """Filters of the plain tone that a text film gets without its own audio."""
    return [
        f"sine=frequency=110:duration={duration:g}[s1]",
        f"sine=frequency=165:duration={duration:g}[s2]",
        "[s1][s2]amix=inputs=2:normalize=0,volume=0.3,afade=t=in:d=1,"
        f"afade=t=out:st={max(duration - 1, 0):g}:d=1,{loudnorm(lufs)}[aout]",
    ]


def _first_sound(file: Path) -> dict[str, str]:
    """Return the length of a file and the index of its first sound stream, when there is one."""
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "format=duration:stream=index"]
    result = subprocess.run([*command, "-of", "default=nw=1", str(file)], capture_output=True, text=True, check=False)
    return dict(line.split("=", 1) for line in result.stdout.splitlines()) if result.returncode == 0 else {}


def has_sound(file: Path) -> bool:
    return "index" in _first_sound(file)


def _length(file: Path) -> float:
    values = _first_sound(file)
    if "index" not in values:
        raise ValueError(f"cannot read any sound from {file.name}")
    return _measured_length(file) if values["duration"] == "N/A" else float(values["duration"])


def _measured_length(file: Path) -> float:
    """Return the time between the first and the last packet of a sound whose file does not store its length."""
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts_time"]
    result = subprocess.run([*command, "-of", "csv=p=0", str(file)], capture_output=True, text=True, check=False)
    times = [float(time) for time in re.findall(r"-?\d+\.\d+", result.stdout)]
    if not times:
        raise ValueError(f"cannot read the length of {file.name}, save it as WAV or MP3")
    return max(times) - min(times)


def cut(audio: Audio, length: float, duration: float) -> list[str]:
    """Return the filters that choose a part of a track and fade its edges."""
    played = min(length - audio.start_s, duration)
    if played <= 0:
        raise ValueError(f"audio starts at {audio.start_s:g} s, but {Path(audio.file).name} lasts {length:.1f} s")
    filters = [f"atrim=start={audio.start_s:g}:duration={duration:g}", "asetpts=PTS-STARTPTS"]
    if audio.fade_in_s:
        filters.append(f"afade=t=in:d={audio.fade_in_s:g}")
    if audio.fade_out_s:
        filters.append(f"afade=t=out:st={max(played - audio.fade_out_s, 0):g}:d={audio.fade_out_s:g}")
    return [*filters, "aformat=channel_layouts=stereo"]


def prepare(audio: Audio, root: Path, duration: float, lufs: float) -> Track:
    """Measure the chosen part of a track, then bring it to the target loudness. The volume lowers it afterwards."""
    file = (root / audio.file).resolve()
    filters = cut(audio, _length(file), duration)
    measured = analyse(file, *filters, target=lufs)
    if isinf(measured.integrated):
        raise ValueError(f"the chosen part of {file.name} is silent")
    filters += [loudnorm_after(measured, lufs), "aresample=48000", f"volume={audio.volume:g}"]
    return Track(file, ",".join([*filters, f"apad=whole_dur={duration:g}"]))
