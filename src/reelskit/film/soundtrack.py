from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from math import inf, isinf, log10
from pathlib import Path

from reelskit import progress
from reelskit.delivery.video_input import sound_input
from reelskit.film.spec import Audio
from reelskit.sound.in_place import in_place
from reelskit.sound.loudness import TRUE_PEAK_DB, analyse, loudnorm, loudnorm_after

SAMPLE_RATE = 48000
MIX_ATTEMPTS = 6
MIX_ACCURACY_LU = 0.1


@dataclass(frozen=True, slots=True)
class Track:
    """Audio file with the filters that cut, fade and level it for one film.

    A mix knows its ``gain`` in dB and its ``sources``. Together they sound like the mix before its limiter.
    """

    file: Path
    filters: str
    role: str = ""
    gain: float = 0
    sources: tuple[Track, ...] = ()

    def made_of(self, tracks: Sequence[Track]) -> Track:
        """Remember what a mix was made of. A mix inside it stands for its own sources."""
        found = [source for track in tracks for source in track.sources or (track,)]
        louder = f"volume={self.gain:.4f}dB"
        return replace(self, sources=tuple(replace(item, filters=f"{item.filters},{louder}") for item in found))


type SoundReport = Callable[[Track | None], None]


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
    result = subprocess.run(
        [*command, "-of", "default=nw=1", *sound_input(file)], capture_output=True, text=True, check=False
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines()) if result.returncode == 0 else {}


def has_sound(file: Path) -> bool:
    return "index" in _first_sound(file)


def _length(file: Path) -> float:
    values = _first_sound(file)
    if "index" not in values:
        raise ValueError(f"cannot read any sound from {file.name}")
    return _measured_length(file) if values["duration"] == "N/A" else float(values["duration"])


def _measured_length(file: Path) -> float:
    """Return the time between the start of a file that does not store its length and the last packet of its sound."""
    entries = "packet=pts_time:format=start_time"
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", entries]
    result = subprocess.run(
        [*command, "-of", "csv=p=0", *sound_input(file)], capture_output=True, text=True, check=False
    )
    times = [float(time) for time in re.findall(r"-?\d+\.\d+", result.stdout)]
    if not times:
        raise ValueError(f"cannot read the length of {file.name}, save it as WAV or MP3")
    return max(times) - min(times)


def remaining(audio: Audio, root: Path) -> float:
    """Return how many seconds a track still has after its ``start_s``. The result can be below 0."""
    return _length((root / audio.file).resolve()) - audio.start_s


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


def chosen_part(audio: Audio, root: Path, duration: float) -> tuple[Path, list[str]]:
    """Return the file of a track with the filters of ``cut``."""
    progress.start("sound")
    file = (root / audio.file).resolve()
    return file, [*in_place(file), *cut(audio, _length(file), duration)]


def prepare(audio: Audio, root: Path, duration: float, lufs: float) -> Track:
    """Bring the chosen part of a track to the target loudness. The volume lowers it afterwards."""
    return to_target(*chosen_part(audio, root, duration), duration, lufs, audio.volume)


def to_target(file: Path, filters: list[str], duration: float, lufs: float, volume: float = 1) -> Track:
    """Measure a track after its filters, then level it."""
    measured = analyse(file, *filters, target=lufs)
    if isinf(measured.integrated):
        raise ValueError(f"the chosen part of {file.name} is silent")
    levelled = [*filters, loudnorm_after(measured, lufs), "aresample=48000", f"volume={volume:g}"]
    gain = lufs - measured.integrated + 20 * log10(volume)
    return Track(file, ",".join([*levelled, f"apad=whole_dur={duration:g}"]), gain=gain)


def save_sound(arguments: list[str], out: Path) -> None:
    """Save sound without compression, for another step of the render."""
    command = ["ffmpeg", "-y", "-v", "error", *arguments, "-c:a", "pcm_f32le", str(out)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-400:]}")


def _gain(gain: float, peak: float) -> list[str]:
    """Change the volume and catch the peaks. Four times the sample rate also shows the peaks between two samples."""
    limiter = f"alimiter=limit={10 ** (peak / 20):.4f}:level=0:latency=1"
    return [f"volume={gain:.2f}dB", f"aresample={4 * SAMPLE_RATE}", limiter, f"aresample={SAMPLE_RATE}"]


def limited(peak: float) -> str:
    """Return the filters that only catch the peaks."""
    return ",".join(_gain(0, peak))


def together(tracks: Sequence[Track]) -> tuple[list[str], str]:
    """Return the inputs and the filters that play tracks at the same time."""
    inputs = [argument for track in tracks for argument in sound_input(track.file)]
    parts = [f"[{index}:a:0]{track.filters}[t{index}]" for index, track in enumerate(tracks)]
    labels = "".join(f"[t{index}]" for index, _ in enumerate(tracks))
    return inputs, ";".join([*parts, f"{labels}amix=inputs={len(tracks)}:normalize=0"])


def add(tracks: Sequence[Track], duration: float, out: Path) -> None:
    """Save the sum of tracks that play together."""
    inputs, sound = together(tracks)
    save_sound([*inputs, "-filter_complex", f"{sound},apad=whole_dur={duration:g}", "-t", f"{duration:g}"], out)


def mix(tracks: Sequence[Track], duration: float, lufs: float, out: Path) -> Track:
    """Play tracks together and bring the sum to the target, which keeps the balance between them."""
    add(tracks, duration, out)
    return one_gain(out, lufs).made_of(tracks)


def one_gain(file: Path, lufs: float, *filters: str, peak: float = TRUE_PEAK_DB, highest_gain: float = inf) -> Track:
    """Bring a finished sound to the target with one gain and no peak above ``peak``, measured after the filters.

    The limiter takes away some loudness, so the gain grows until the result fits or the highest gain is reached.
    """
    gain = 0.0
    for _ in range(MIX_ATTEMPTS):
        missing = lufs - analyse(file, *filters, *_gain(gain, peak), target=lufs).integrated
        next_gain = min(gain + missing, highest_gain)
        if isinf(missing) or abs(missing) <= MIX_ACCURACY_LU or next_gain == gain:
            break
        gain = next_gain
    return Track(file, ",".join([*filters, *_gain(gain, peak)]), gain=round(gain, 2))
