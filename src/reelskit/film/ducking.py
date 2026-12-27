"""Mix of a voice and music for a text film, with the music lowered while the voice speaks."""

from __future__ import annotations

import re
import subprocess
import tempfile
import wave
from array import array
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import zip_longest
from math import log10
from pathlib import Path

from reelskit.delivery.video_input import sound_input
from reelskit.film.soundtrack import Track, chosen_part, prepare, save_sound, to_target
from reelskit.film.spec import MUSIC, VOICE, Audio, FilmSpec
from reelskit.sound.loudness import SILENCE_LUFS, TRUE_PEAK_DB
from reelskit.standards import DUCK_ATTACK_S, DUCK_DB, DUCK_MIN_PAUSE_S, DUCK_RELEASE_S, MUSIC_BELOW_VOICE_DB

VOICE_LUFS = -20.0
SPEECH_PEAK_DB = -14.0
SAMPLE_RATE = 48_000
CURVE_RATE = 1000
CURVE_FULL = 32_767
LOWEST_CEILING_DB = -24.0
PEAK_RESERVE_DB = 1.0
BEYOND_EDGE_S = 1.0
LOWERED_FILE = "lowered.wav"

type Pause = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Layer:
    """Sound file with the filters that cut it for the film and bring it to a known loudness in the mix."""

    file: Path
    lufs: float
    filters: str


@dataclass(frozen=True, slots=True)
class Mix:
    """Both layers and the pauses of the voice, in seconds of the film."""

    voice: Layer
    music: Layer
    pauses: tuple[Pause, ...]
    duration: float
    depth: float


def _listen(file: Path, filters: str) -> str:
    """Run filters that only measure and return what they print."""
    command = ["ffmpeg", "-hide_banner", "-nostats", *sound_input(file), "-vn", "-af", filters, "-f", "null", "-"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-400:]}")
    return result.stderr


def _loudness(file: Path, filters: str) -> float:
    """Return the integrated loudness. It is much faster than ``analyse``, and silence gives -70 LUFS."""
    printed = re.findall(r"\bI: +(-?[\d.]+) LUFS", _listen(file, f"{filters},ebur128=framelog=verbose"))
    if not printed:
        raise RuntimeError(f"ffmpeg printed no loudness of {file.name}")
    return float(printed[-1])


def _layer(audio: Audio, root: Path, duration: float, lufs: float) -> Layer:
    file, cut = chosen_part(audio, root, duration)
    filters = ",".join([*cut, f"aresample={SAMPLE_RATE}", f"apad=whole_dur={duration:g}"])
    measured = _loudness(file, filters)
    if measured <= SILENCE_LUFS:
        raise ValueError(f"the chosen part of {file.name} is silent")
    level = lufs + 20 * log10(audio.volume)
    return Layer(file, level, f"{filters},volume={level - measured:.2f}dB")


def find_pauses(voice: Layer, duration: float) -> tuple[Pause, ...]:
    """Find the pauses that are long enough for the music to return. Shorter gaps between words do not count.

    A pause at an edge of the film reaches beyond it, so the music does not rise or fall there.
    """
    threshold = voice.lufs + SPEECH_PEAK_DB
    printed = _listen(voice.file, f"{voice.filters},silencedetect=noise={threshold:g}dB:duration={DUCK_MIN_PAUSE_S:g}")
    starts, ends = (map(float, re.findall(rf"silence_{edge}: (-?[\d.]+)", printed)) for edge in ("start", "end"))
    beyond = duration + BEYOND_EDGE_S
    return tuple(
        (start if start > DUCK_ATTACK_S else -BEYOND_EDGE_S, end if end < duration - DUCK_ATTACK_S else beyond)
        for start, end in zip_longest(starts, ends, fillvalue=duration)
    )


def plan(voice: Audio, music: Audio, root: Path, duration: float, depth: float | None = None) -> Mix:
    """Measure both files. The result does not depend on how loud they are, only on their ``volume``."""
    speech = _layer(voice, root, duration, VOICE_LUFS)
    background = _layer(music, root, duration, VOICE_LUFS - MUSIC_BELOW_VOICE_DB)
    return under_voice(speech, background, duration, depth)


def under_voice(voice: Layer, music: Layer, duration: float, depth: float | None) -> Mix:
    """Find the pauses of the voice, in which the music returns."""
    return Mix(voice, music, find_pauses(voice, duration), duration, DUCK_DB if depth is None else depth)


def gain_curve(mix: Mix) -> array[int]:
    """Return the volume of the music for every millisecond, as 16-bit samples. It is low before the voice starts."""
    curve = array("h", [_gain(mix.depth)]) * round((mix.duration + BEYOND_EDGE_S) * CURVE_RATE)
    for start, end in mix.pauses:
        for index in range(max(round(start * CURVE_RATE), 0), min(round(end * CURVE_RATE), len(curve))):
            second = index / CURVE_RATE
            returned = min((second - start) / DUCK_RELEASE_S, (end - second) / DUCK_ATTACK_S, 1)
            curve[index] = _gain(mix.depth * (1 - returned))
    return curve


def _gain(depth: float) -> int:
    return round(CURVE_FULL * 10 ** (-depth / 20))


def _save_curve(mix: Mix, file: Path) -> None:
    with wave.open(str(file), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(CURVE_RATE)
        handle.writeframes(gain_curve(mix).tobytes())


def _lowered(music: Layer, first_input: int) -> str:
    """Return the filters that apply the curve, the input after the music, to the music."""
    return (
        f"[{first_input}:a:0]{music.filters}[music];"
        f"[{first_input + 1}:a:0]aresample={SAMPLE_RATE},pan=stereo|c0=c0|c1=c0[curve];"
        "[music][curve]amultiply"
    )


def save_music(mix: Mix, out: Path) -> None:
    """Save only the music, lowered while the voice speaks."""
    curve = out.with_name("curve.wav")
    _save_curve(mix, curve)
    inputs = [*sound_input(mix.music.file), *sound_input(curve)]
    save_sound([*inputs, "-filter_complex", _lowered(mix.music, 0), "-t", f"{mix.duration:g}"], out)


def _save_mix(mix: Mix, folder: Path) -> Path:
    """Save the mix, and next to it the lowered music alone."""
    curve, out = folder / "curve.wav", folder / "mix.wav"
    _save_curve(mix, curve)
    graph = (
        f"[0:a:0]{mix.voice.filters}[voice];{_lowered(mix.music, 1)},asplit[low][alone];"
        "[voice][low]amix=inputs=2:normalize=0[out]"
    )
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for file in (mix.voice.file, mix.music.file, curve):
        command += sound_input(file)
    command += ["-filter_complex", graph]
    for label, file in (("[alone]", folder / LOWERED_FILE), ("[out]", out)):
        command += ["-map", label, "-t", f"{mix.duration:g}", "-c:a", "pcm_f32le", str(file)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg cannot mix the voice with the music: {result.stderr[-400:]}")
    return out


def _limiter(mixed: Path, lufs: float) -> str:
    """Lower the peaks until the mix can reach the target with one constant gain.

    The loudness step would otherwise change its gain all the time, and move the music in the pauses.
    """
    ceiling = 0.0
    for _ in range(4):
        level = _loudness(mixed, _limit(ceiling))
        ceiling = min(max(level + TRUE_PEAK_DB - PEAK_RESERVE_DB - lufs, LOWEST_CEILING_DB), 0)
    return _limit(ceiling)


def _limit(ceiling: float) -> str:
    return f"alimiter=limit={ceiling:.2f}dB:level=false:latency=1"


def _only_sound(spec: FilmSpec, root: Path) -> Track | None:
    """Prepare the sound of a film with one file. ``audio`` counts as music."""
    for name, sound in spec.sounds.items():
        return replace(prepare(sound, root, spec.duration_s, spec.lufs), role=VOICE if name == VOICE else MUSIC)
    return None


@contextmanager
def film_sound(spec: FilmSpec, root: Path) -> Iterator[Track | None]:
    """Yield the own sound of a film, or None. A voice with music is mixed into a file that is deleted afterwards."""
    if spec.voice is None or spec.music is None:
        yield _only_sound(spec, root)
        return
    mix = plan(spec.voice, spec.music, root, spec.duration_s, spec.duck_db)
    with tempfile.TemporaryDirectory(prefix="reels-mix-") as temporary:
        mixed = _save_mix(mix, Path(temporary))
        track = to_target(mixed, [_limiter(mixed, spec.lufs)], spec.duration_s, spec.lufs)
        voice = Track(mix.voice.file, mix.voice.filters, VOICE)
        yield track.made_of([voice, Track(mixed.with_name(LOWERED_FILE), "anull", MUSIC)])


def voice_over_music(spec: FilmSpec, root: Path) -> float | None:
    """Return how many dB the voice is above the lowered music while it speaks, or None without both of them."""
    if spec.voice is None or spec.music is None:
        return None
    return distance(plan(spec.voice, spec.music, root, spec.duration_s, spec.duck_db))


def distance(mix: Mix) -> float | None:
    """Return how many dB the voice is above the music under it, or None when no music plays there."""
    pauses = "+".join(f"between(t,{start:g},{end:g})" for start, end in mix.pauses) or "0"
    spoken = f"asetnsamples=480,aselect='not({pauses})',asetpts=N/SR/TB,apad=pad_dur=1"
    voice, music = (_loudness(layer.file, f"{layer.filters},{spoken}") for layer in (mix.voice, mix.music))
    return voice - music + mix.depth if music > SILENCE_LUFS else None
