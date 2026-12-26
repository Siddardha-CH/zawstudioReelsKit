from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import caption_edit, console
from reelskit.cli.arguments import Commands
from reelskit.project import caption_formats, captions
from reelskit.project.config import caption_notes, film_length


def _captions(args: argparse.Namespace) -> int:
    data = args.project_dir / "data"
    if not data.is_dir():
        raise FileNotFoundError(f"no such project: {args.project_dir}")
    target: Path = data / captions.FILE_NAME
    source: Path | None = args.file
    if source is None and not target.is_file():
        command = f"reels captions {args.project_dir} <file>"
        raise FileNotFoundError(f"no {target}, import an SRT, WebVTT or ASS file first: {command}")
    if caption_edit.requested(args):
        return caption_edit.run(args, target)
    problems: list[str] = []
    if source is None:
        items = captions.load(target)
        problems = captions.text_problems(items)
    else:
        text, encoding = captions.decode(source.read_bytes())
        if encoding != "UTF-8":
            print(f"Note: {source.name} was read as {encoding}. Check the special characters.")
        items, problems = caption_formats.parse(text, source.suffix)
    console.provide(captions=len(items))
    problems += captions.timing_problems(items, film_length(args.project_dir))
    for note in caption_notes(args.project_dir, items):
        console.warning(note)
    if source is not None and not problems:
        if not args.replace and target.is_file() and captions.load(target) != items:
            raise FileExistsError(f"{target} holds other captions, add --replace to overwrite them")
        captions.save(target, items)
        return console.report([], f"{len(items)} captions imported to {target}")
    return console.report(problems, f"{len(items)} captions have correct times")


def register(commands: Commands) -> None:
    command = commands.add_parser("captions", help="import captions from a file and check their timing")
    command.add_argument("project_dir", type=Path)
    command.add_argument(
        "file", type=Path, nargs="?", help=".srt, .vtt or .ass file (default: check data/captions.json)"
    )
    command.add_argument("--replace", action="store_true", help="overwrite other captions in data/captions.json")
    caption_edit.add_options(command)
    command.set_defaults(handler=_captions)
