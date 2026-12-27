"""Finds the words of a recording with a speech model on this computer. Nothing here uses the network."""

from __future__ import annotations

from pathlib import Path

from reelskit.delivery.runner import require_ffmpeg, run_ffmpeg
from reelskit.delivery.video_input import sound_input
from reelskit.sound import speech_filter, speech_model
from reelskit.sound.words import SpokenWord, in_order

RATE = 16_000


def _samples(recording: Path) -> bytes:
    """Decode a recording to mono floats. Sound that starts later than its picture gets silence in front."""
    if not recording.is_file():
        raise FileNotFoundError(f"the file does not exist: {recording}")
    require_ffmpeg()
    mono = ("-vn", "-af", f"aresample={RATE}:first_pts=0", "-ac", "1", "-f", "f32le", "-")
    try:
        return run_ffmpeg(*sound_input(recording), *mono)
    except RuntimeError:
        raise ValueError(f"cannot read any sound from {recording.name}") from None


def uses_filter(model: str) -> bool:
    """Tell if a model is a file for the ``whisper`` filter of ffmpeg. All others need the package faster-whisper."""
    return model not in speech_model.MODELS and Path(model).is_file()


def find_words(recording: Path, model: str = speech_model.DEFAULT, language: str | None = None) -> list[SpokenWord]:
    """Return every word of a recording with its start and end in seconds, in the order of speech.

    ``model`` is a name from ``speech_model.MODELS``, a folder with a converted model or a ``ggml`` file of
    whisper.cpp. It must be on this computer already. Without a language the model finds it on its own.
    """
    if uses_filter(model):
        speech_filter.require()
        return in_order(speech_filter.transcribe(_samples(recording), RATE, Path(model), language))
    folder = speech_model.require(model)
    return in_order(speech_model.transcribe(_samples(recording), folder, language))
