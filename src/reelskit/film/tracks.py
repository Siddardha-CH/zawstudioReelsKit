"""Sounds of a text film that start at their own times: a voice, music and effects in one mix."""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from functools import cache
from itertools import batched
from math import log10
from pathlib import Path

from reelskit.delivery.video_input import sound_input
from reelskit.film import ducking
from reelskit.film.clips import MEASURABLE_S
from reelskit.film.ducking import PEAK_RESERVE_DB, VOICE_LUFS, Layer
from reelskit.film.soundtrack import SAMPLE_RATE, Track, add, chosen_part, one_gain, remaining
from reelskit.film.spec import EFFECT, MUSIC, TRACK_ROLES, VOICE, Audio, FilmSpec, SoundTrack
from reelskit.sound.loudness import SILENCE_LUFS, TRUE_PEAK_DB, analyse
from reelskit.standards import EFFECT_PEAK_OVER_VOICE_DB, MAX_PEAK_CUT_DB, MUSIC_BELOW_VOICE_DB

INPUTS_AT_ONCE = 32


@dataclass(frozen=True, slots=True)
class _Part:
    """The used part of a sound file, saved without a change of its volume."""

    file: Path
    lufs: float
    peak: float


@dataclass(frozen=True, slots=True)
class _Placed:
    """Sound of the film with its start in seconds of the film."""

    track: SoundTrack
    start: float
    part: _Part


def all_tracks(spec: FilmSpec) -> tuple[SoundTrack, ...]:
    """Return every sound file of the film. ``voice``, ``music`` and ``audio`` start with the film."""
    roles = {"voice": VOICE, "music": MUSIC, "audio": MUSIC}
    fields = (SoundTrack(**asdict(sound), role=roles[name]) for name, sound in spec.sounds.items())
    return (*fields, *spec.tracks)


def start_of(track: SoundTrack, spec: FilmSpec) -> float:
    """Return when a sound starts in the film. A scene counts from the first frame that shows it."""
    if track.scene is None:
        return track.at
    scene = next((scene for scene in spec.scenes if scene.name == track.scene), None)
    if scene is None:
        raise ValueError(f"no scene has the name '{track.scene}'")
    return scene.frames(spec.fps).start / spec.fps + track.at


def _save_part(audio: Audio, root: Path, length: float, out: Path) -> _Part:
    """Cut and measure a sound in one step. Loudness is measured in blocks of 0.4 s, so a short sound gets silence."""
    file, cut = chosen_part(audio, root, length)
    filters = [
        *cut,
        f"aresample={SAMPLE_RATE}",
        f"apad=whole_dur={MEASURABLE_S}",
        "ebur128=peak=sample:framelog=verbose",
    ]
    command = ["ffmpeg", "-y", "-hide_banner", "-nostats", *sound_input(file), "-vn", "-af", ",".join(filters)]
    command += ["-c:a", "pcm_f32le", str(out)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-400:]}")
    lufs, peak = (re.findall(rf"\b{name}: +(-?[\d.]+|-inf) ", result.stderr) for name in ("I", "Peak"))
    if not lufs or not peak:
        raise RuntimeError(f"ffmpeg printed no loudness of {file.name}")
    if float(lufs[-1]) <= SILENCE_LUFS:
        raise ValueError(f"the chosen part of {file.name} is silent")
    return _Part(out, float(lufs[-1]), float(peak[-1]))


def _placed(spec: FilmSpec, root: Path, folder: Path) -> list[_Placed]:
    """Save the used part of every file once, also when the film plays it many times."""
    parts: dict[tuple[Audio, float], _Part] = {}
    rest = cache(lambda audio: remaining(audio, root))
    placed: list[_Placed] = []
    for track in all_tracks(spec):
        audio = Audio(track.file, track.start_s, fade_in_s=track.fade_in_s, fade_out_s=track.fade_out_s)
        start = start_of(track, spec)
        key = audio, min(rest(audio), spec.duration_s - start)
        if key not in parts:
            parts[key] = _save_part(audio, root, key[1], folder / f"part{len(parts)}.wav")
        placed.append(_Placed(track, start, parts[key]))
    return placed


def _gain(placed: _Placed, music_lufs: float) -> float:
    """Return the change of volume that gives every role its level, whatever the level of the file is.

    A short sound with a high peak measures much quieter than it sounds, so the peak of an effect is limited too.
    """
    track, part = placed.track, placed.part
    gain = (music_lufs if track.role == MUSIC else VOICE_LUFS) - part.lufs
    if track.role == EFFECT:
        gain = min(gain, VOICE_LUFS + EFFECT_PEAK_OVER_VOICE_DB - part.peak)
    return gain + 20 * log10(track.volume)


def _save_sum(tracks: Sequence[Track], duration: float, out: Path) -> Path:
    """Play tracks together. Many of them are added in groups, because a system limits the length of a command."""
    if len(tracks) > INPUTS_AT_ONCE:
        groups = enumerate(batched(tracks, INPUTS_AT_ONCE, strict=False))
        sums = [_save_sum(group, duration, out.with_stem(f"{out.stem}-{index}")) for index, group in groups]
        tracks = [Track(file, "anull") for file in sums]
    add(tracks, duration, out)
    return out


def _levelled(sound: _Placed, music_lufs: float) -> Track:
    delay = round(sound.start * SAMPLE_RATE)
    return Track(sound.part.file, f"volume={_gain(sound, music_lufs):.2f}dB,adelay={delay}S:all=1")


def _save_roles(spec: FilmSpec, root: Path, folder: Path) -> dict[str, Path]:
    placed = _placed(spec, root, folder)
    by_role = {role: [sound for sound in placed if sound.track.role == role] for role in TRACK_ROLES}
    music_lufs = VOICE_LUFS - MUSIC_BELOW_VOICE_DB if by_role[VOICE] else VOICE_LUFS
    return {
        role: _save_sum([_levelled(sound, music_lufs) for sound in sounds], spec.duration_s, folder / f"{role}.wav")
        for role, sounds in by_role.items()
        if sounds
    }


def _speech(spec: FilmSpec, voice: Path) -> Layer:
    quietest = min(track.volume for track in all_tracks(spec) if track.role == VOICE)
    return Layer(voice, VOICE_LUFS + 20 * log10(quietest), "anull")


def voice_pauses(spec: FilmSpec, root: Path, folder: Path) -> tuple[ducking.Pause, ...]:
    """Find the pauses of all voices together, without the work for the other sounds."""
    voices = tuple(track for track in all_tracks(spec) if track.role == VOICE)
    alone = replace(spec, audio=None, voice=None, music=None, tracks=voices)
    return ducking.find_pauses(_speech(alone, _save_roles(alone, root, folder)[VOICE]), spec.duration_s)


def _under_voice(spec: FilmSpec, voice: Path, music: Path) -> ducking.Mix:
    background = Layer(music, VOICE_LUFS - MUSIC_BELOW_VOICE_DB, "anull")
    return ducking.under_voice(_speech(spec, voice), background, spec.duration_s, spec.duck_db)


def save_stems(spec: FilmSpec, root: Path, folder: Path) -> dict[str, Path]:
    """Save the sound of every role that the film uses, as long as the film. Their sum is the mix before its target.

    The music is already lowered while the voice speaks.
    """
    stems = _save_roles(spec, root, folder)
    if VOICE in stems and MUSIC in stems:
        lowered = folder / ducking.LOWERED_FILE
        ducking.save_music(_under_voice(spec, stems[VOICE], stems[MUSIC]), lowered)
        stems[MUSIC] = lowered
    return stems


def level_effects(mixed: Path, lufs: float) -> Track:
    """Bring a mix that can hold effects to the target.

    Effects have sharp peaks, and the compression of the film makes them a little higher, so they get a reserve. A mix
    whose peaks would lose too much stays quieter than the target.
    """
    highest_peak = TRUE_PEAK_DB - PEAK_RESERVE_DB
    highest_gain = highest_peak + MAX_PEAK_CUT_DB - analyse(mixed).peak
    return one_gain(mixed, lufs, peak=highest_peak, highest_gain=highest_gain)


def film_mix(spec: FilmSpec, root: Path, clips: Sequence[Track], folder: Path) -> Track:
    """Mix all sounds of the film with the prepared sound of its clips and bring the sum to the target."""
    stems = [Track(file, "anull", role) for role, file in save_stems(spec, root, folder).items()]
    mixed = folder / "mix.wav"
    add([*stems, *clips], spec.duration_s, mixed)
    return level_effects(mixed, spec.expected_lufs).made_of([*stems, *clips])


def voice_over_music(spec: FilmSpec, root: Path) -> float | None:
    """Return how many dB the voice is above the music while it speaks, or None when they do not play together."""
    if not spec.tracks:
        return ducking.voice_over_music(spec, root)
    if not {VOICE, MUSIC} <= {track.role for track in all_tracks(spec)}:
        return None
    with tempfile.TemporaryDirectory(prefix="reels-tracks-") as temporary:
        roles = _save_roles(spec, root, Path(temporary))
        return ducking.distance(_under_voice(spec, roles[VOICE], roles[MUSIC]))
