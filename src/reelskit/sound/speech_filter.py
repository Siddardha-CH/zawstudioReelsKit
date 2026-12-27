"""Speech recognition with the ``whisper`` filter of ffmpeg and a model file of whisper.cpp."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from reelskit.delivery.runner import require_ffmpeg, run_ffmpeg
from reelskit.sound.speech_parts import recorded_words, without_pauses
from reelskit.sound.words import SpokenWord, unknown_language

LONGEST_PART_S = 3600
SAMPLE_BYTES = 4
_WORD = re.compile(
    r'\{"start":(?P<start>\d+),"end":(?P<end>\d+),"text":"(?P<text>.*?)"(,"language":"(?P<language>[^"]*)")?\}'
)


def shortcoming() -> str:
    """Say why the filter cannot be used, or nothing when it can.

    It separates words since ffmpeg 9.0, which also gave it the option ``translate``.
    """
    command = ["ffmpeg", "-hide_banner", "-h", "filter=whisper"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if not result.stdout.startswith("Filter whisper"):
        return "this build of ffmpeg has no whisper filter"
    return "" if " translate " in result.stdout else "the whisper filter of this ffmpeg has no word times"


def require() -> None:
    require_ffmpeg()
    if problem := shortcoming():
        raise RuntimeError(f"{problem}. Use ffmpeg 9.0 or newer with whisper, or --model with a name such as small")


def _escaped(name: str) -> str:
    """Escape a file name twice: for the value of an option and for the list of filters."""
    return re.sub(r"([\\'\[\],;])", r"\\\1", re.sub(r"([\\':])", r"\\\1", name))


def _read(output: str, language: str | None) -> list[SpokenWord]:
    """Read one word from each line. The filter does not escape quotes in a text, so this is not always valid JSON.

    With a language that it does not know, the filter still writes words, but wrong ones.
    """
    lines = list(filter(None, map(_WORD.fullmatch, output.splitlines())))
    if any(line["language"] == "unknown" for line in lines):
        raise unknown_language(language)
    return [SpokenWord(line["text"].strip(), int(line["start"]) / 1000, int(line["end"]) / 1000) for line in lines]


def transcribe(samples: bytes, rate: int, model: Path, language: str | None) -> list[SpokenWord]:
    """Recognize speech in mono floats. The filter hears up to one hour at once, so no word is cut in two."""
    speech, parts = without_pauses(samples, rate)
    if not parts:
        return []
    seconds = min(len(speech) // (SAMPLE_BYTES * rate) + 1, LONGEST_PART_S)
    options = f"model={_escaped(model.name)}:language={language or 'auto'}:queue={seconds}:use_gpu=0:max_len=1"
    sound = ("-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-")
    whisper = f"whisper={options}:format=json:destination=-"
    output = run_ffmpeg(*sound, "-af", whisper, "-f", "null", "-", data=speech, folder=model.parent)
    return recorded_words(_read(output.decode("utf-8", "replace"), language), parts)
