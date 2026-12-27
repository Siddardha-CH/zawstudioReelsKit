from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import caption_edit, console, speech
from reelskit.project import spoken_captions
from reelskit.project.captions import Caption
from reelskit.project.config import film_length
from reelskit.sound.speech import find_words
from reelskit.sound.speech_model import DEFAULT


def add_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--from-audio", type=Path, metavar="FILE", help="find the words of a recording with a speech model"
    )
    speech.add_options(command)


def refuse_wrong_options(args: argparse.Namespace) -> None:
    if args.from_audio is None:
        if args.yes or args.model is not None or (args.language is not None and not args.export):
            raise ValueError("--model, --language and --yes work only with --from-audio, --language also with --export")
    elif args.file is not None or caption_edit.requested(args):
        raise ValueError("--from-audio works alone: import a file or change the saved captions in another step")


def listen(args: argparse.Namespace, target: Path) -> list[Caption] | None:
    """Turn a recording into captions, or return None when the user does not want to download the model."""
    recording: Path = args.from_audio
    if not recording.is_file():
        raise FileNotFoundError(f"the file does not exist: {recording}")
    if target.is_file() and not args.replace:
        raise FileExistsError(f"{target} holds other captions, add --replace to overwrite them")
    start, model = spoken_captions.start_second(args.project_dir, recording), args.model or DEFAULT
    if not speech.prepare(model, agreed=args.yes):
        return None
    console.show(f"Listening to {recording.name} on this computer. A long recording takes a while.")
    words = find_words(recording, model, args.language)
    if not words:
        raise ValueError(f"no words found in {recording.name}, check its sound, --language and --model")
    return spoken_captions.from_words(words, start, film_length(args.project_dir))
