"""Options and the question that every command with speech recognition shares."""

from __future__ import annotations

import argparse
import re

from reelskit.cli import console, json_output
from reelskit.sound import speech_model
from reelskit.sound.speech import uses_filter


def _language(text: str) -> str:
    if not re.fullmatch("[a-z]{2,3}(-[A-Za-z0-9]+)*", text):
        raise argparse.ArgumentTypeError(f"must be a language code such as en or pl, not '{text}'")
    return text


def add_options(command: argparse.ArgumentParser) -> None:
    names = ", ".join(speech_model.MODELS)
    command.add_argument(
        "--model",
        help=f"speech model: {names}, a folder or a ggml file for ffmpeg (default: {speech_model.DEFAULT})",
    )
    command.add_argument("--language", type=_language, help="language of the recording, such as en (default: found)")
    command.add_argument("--yes", action="store_true", help="download a missing speech model without a question")


def prepare(name: str, *, agreed: bool) -> bool:
    """Download a missing model after a yes. The result is False when the user does not want it."""
    model = None if uses_filter(name) else speech_model.to_download(name)
    if model is None:
        return True
    source = f"{speech_model.SITE}/{model.repository}"
    question = (
        f"The speech model {name} is not on this computer yet. Download {model.megabytes} MB from {source} (MIT "
        "license)? Your recording stays on this computer."
    )
    if not agreed and not console.confirmed(question, "nothing was downloaded"):
        console.show("Nothing was downloaded. Answer y or add --yes to load the speech model.")
        return False
    speech_model.download(model, is_quiet=json_output.active() is not None)
    console.success(f"speech model {name} downloaded from {source}")
    return True
