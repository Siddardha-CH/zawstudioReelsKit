"""Sound of a score whose ``compose()`` returns a dictionary with one track for each role."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from reelskit.film.soundtrack import Track, add, save_sound
from reelskit.film.spec import MUSIC, TRACK_ROLES
from reelskit.film.tracks import level_effects
from reelskit.sound.mix import as_stereo, write_wav
from reelskit.sound.synth import Audio


def _stereo(role: str, sound: Any) -> Audio:
    try:
        track = as_stereo(sound)
        if not len(track):
            raise ValueError("sound is empty")
        return track
    except (TypeError, ValueError) as error:
        raise ValueError(f"{role}: {error}") from None


def as_tracks(sounds: Mapping[Any, Any]) -> dict[str, Audio]:
    """Check the names and the sounds of a dictionary."""
    names = ", ".join(map(repr, sounds)) or "nothing"
    if not sounds or not set(sounds) <= set(TRACK_ROLES):
        raise ValueError(f"a dictionary can hold only 'voice', 'music' and 'effect', not {names}")
    return {role: _stereo(role, sounds[role]) for role in TRACK_ROLES if role in sounds}


def music_of(sounds: Mapping[Any, Any]) -> Audio:
    """Return the music, or all tracks together when the score has none."""
    tracks = as_tracks(sounds)
    if MUSIC in tracks:
        return tracks[MUSIC]
    total = np.zeros((max(map(len, tracks.values())), 2))
    for track in tracks.values():
        total[: len(track)] += track
    return total


def save_mix(sounds: Mapping[Any, Any], duration: float, lufs: float, out: Path) -> Track:
    """Play the tracks together and bring them to the target with one gain, which keeps the balance between them.

    One divisor for all of them keeps the peaks of a loud track inside the file.
    """
    tracks = as_tracks(sounds)
    highest = max(1.0, *(float(np.abs(track).max(initial=0)) for track in tracks.values()))
    files = {role: write_wav(out.with_name(f"{role}.wav"), track / highest) for role, track in tracks.items()}
    parts = [Track(file, "anull", role) for role, file in files.items()]
    mixed = out.with_name("mix.wav")
    add(parts, duration, mixed)
    track = level_effects(mixed, lufs)
    save_sound(["-i", str(mixed), "-af", track.filters], out)
    return Track(out, "anull", gain=track.gain).made_of(parts)
