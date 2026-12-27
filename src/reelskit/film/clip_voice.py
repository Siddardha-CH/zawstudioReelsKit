"""Clips of a text film whose sound covers the voice."""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from math import log10
from pathlib import Path

from reelskit.film.ducking import Pause
from reelskit.film.spec import VOICE, FilmSpec, Scene
from reelskit.film.tracks import all_tracks, voice_pauses
from reelskit.standards import MIN_VOICE_OVER_MUSIC_DB

NOTICEABLE_SPEECH_S = 0.3


def _speech_s(scene: Scene, pauses: Sequence[Pause]) -> float:
    silence = sum(max(min(end, scene.end) - max(start, scene.start), 0) for start, end in pauses)
    return scene.end - scene.start - silence


def loud_clips(spec: FilmSpec, root: Path) -> dict[int, int]:
    """Return how many dB the voice is above the clip, for every scene in which it speaks over a clip that is too loud.

    Voices and clips are brought to the same loudness, so only their volumes make the difference.
    """
    voice = min((track.volume for track in all_tracks(spec) if track.role == VOICE), default=None)
    if voice is None:
        return {}
    distances = {
        number: round(20 * log10(voice / scene.clip.volume))
        for number, scene in enumerate(spec.scenes, start=1)
        if scene.clip and scene.clip.volume
    }
    loud = {number: distance for number, distance in distances.items() if distance < MIN_VOICE_OVER_MUSIC_DB}
    if not loud:
        return {}
    with tempfile.TemporaryDirectory(prefix="reels-voice-") as temporary:
        pauses = voice_pauses(spec, root, Path(temporary))
    return {
        number: distance
        for number, distance in loud.items()
        if _speech_s(spec.scenes[number - 1], pauses) >= NOTICEABLE_SPEECH_S
    }
