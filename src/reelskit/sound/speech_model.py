"""Speech recognition with faster-whisper, an optional package. Only ``download`` uses the network."""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelskit.motion.render import packages_fix
from reelskit.sound.words import SpokenWord, unknown_language

PACKAGES = {"faster_whisper": "faster-whisper", "huggingface_hub": "huggingface_hub"}
EXTRA = "speech"
SITE = "https://huggingface.co"
FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.*")
OPTIONAL_FILES = ("preprocessor_config.json",)
DEFAULT = "small"


@dataclass(frozen=True, slots=True)
class Model:
    """A published model. The commit is fixed, so a name always stands for the same files."""

    name: str
    commit: str
    megabytes: int

    @property
    def repository(self) -> str:
        return f"Systran/faster-whisper-{self.name}"


MODELS = {
    model.name: model
    for model in (
        Model("tiny", "d90ca5fe260221311c53c58e660288d3deb8d356", 78),
        Model("base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66", 148),
        Model("small", "536b0662742c02347bc0e980a01041f333bce120", 486),
        Model("medium", "08e178d48790749d25932bbc082711ddcfdfbc4f", 1531),
        Model("large-v3", "edaa852ec7e145841d8ffdb056a99866b5f0a478", 3091),
    )
}


def missing_packages() -> list[str]:
    return [name for module, name in PACKAGES.items() if importlib.util.find_spec(module) is None]


def _is_complete(folder: Path) -> bool:
    """Tell if every needed file is there. Without its tokenizer, faster-whisper would load one from the internet."""
    return all(any(folder.glob(pattern)) for pattern in FILES)


def _hub() -> Any:
    """Import the client of Hugging Face without its usage data. It reads these settings only once."""
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    import huggingface_hub

    return huggingface_hub


def _snapshot(model: Model, *, is_offline: bool) -> Path:
    """Return the folder of a model. No stored sign-in is sent, because the models are public."""
    folder = _hub().snapshot_download(
        model.repository,
        revision=model.commit,
        allow_patterns=[*FILES, *OPTIONAL_FILES],
        token=False,
        local_files_only=is_offline,
    )
    return Path(folder)


def _find(name: str) -> Path | None:
    """Return the folder of a model, or None when a published one is not on this computer yet."""
    if missing := missing_packages():
        raise RuntimeError(f"missing packages: {', '.join(missing)}. Run: {packages_fix(EXTRA)}")
    if model := MODELS.get(name):
        try:
            folder = _snapshot(model, is_offline=True)
        except FileNotFoundError:
            return None
        return folder if _is_complete(folder) else None
    folder = Path(name)
    if not folder.is_dir():
        choices = f"{', '.join(MODELS)}, a folder with a converted model or a ggml file of whisper.cpp"
        raise ValueError(f"unknown speech model: {name}. Use one of: {choices}")
    if not _is_complete(folder):
        raise ValueError(f"{folder} is not a complete speech model, it needs the files {', '.join(FILES)}")
    return folder


def to_download(name: str) -> Model | None:
    """Return the published model behind a name when it is not on this computer yet."""
    return None if _find(name) else MODELS[name]


def require(name: str) -> Path:
    folder = _find(name)
    if folder is None:
        raise FileNotFoundError(f"the speech model {name} is not on this computer yet, reels captions can download it")
    return folder


def download(model: Model, *, is_quiet: bool = False) -> None:
    """Load a model into the cache that all programs with Hugging Face models share."""
    if is_quiet:
        _hub().utils.disable_progress_bars()
    try:
        is_complete = _is_complete(_snapshot(model, is_offline=False))
    except Exception as error:
        raise RuntimeError(f"the speech model {model.name} was not downloaded: {error}") from error
    if not is_complete:
        raise RuntimeError(f"the speech model {model.name} was not downloaded: some of its files are missing")


def _whole_words(pieces: Iterable[Any]) -> Iterator[SpokenWord]:
    """Join the pieces of a word such as ``well`` and ``-known``. Only its first piece has a space in front."""
    word: list[Any] = []
    for piece in pieces:
        if word and piece.word.startswith(" "):
            yield _joined(word)
            word = []
        word.append(piece)
    if word:
        yield _joined(word)


def _joined(pieces: list[Any]) -> SpokenWord:
    text = "".join(piece.word for piece in pieces).strip()
    return SpokenWord(text, float(pieces[0].start), float(pieces[-1].end))


def transcribe(samples: bytes, folder: Path, language: str | None) -> list[SpokenWord]:
    """Recognize speech in mono floats with 16 000 samples per second, on the processor of this computer."""
    import numpy as np
    from faster_whisper import WhisperModel

    model = WhisperModel(str(folder), device="cpu", compute_type="int8")
    if language is not None and language not in model.supported_languages:
        raise unknown_language(language)
    sound = np.frombuffer(samples, "<f4")
    segments, _ = model.transcribe(sound, language=language, word_timestamps=True, vad_filter=True)
    return [word for segment in segments for word in _whole_words(segment.words or ())]
