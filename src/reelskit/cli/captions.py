from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from reelskit.cli import caption_edit, console
from reelskit.cli.arguments import Commands
from reelskit.delivery.output import replacing
from reelskit.project import caption_formats, captions
from reelskit.project.config import caption_notes, film_length


def _export(args: argparse.Namespace, items: list[captions.Caption], duration: float | None) -> int:
    project: Path = args.project_dir
    name = os.path.basename(os.path.abspath(project))
    if args.language is not None:
        if not re.fullmatch(r"[A-Za-z]+(?:-[A-Za-z0-9]+)*", args.language):
            raise ValueError("--language needs a language code such as pl or en-GB")
        name += f".{args.language}"
    out = project / "out" / f"{name}.{args.export}"
    content = captions.export(items, webvtt=args.export == "vtt", duration=duration).encode("utf-8")
    if out.is_symlink() or out.parent.resolve() != project.resolve() / "out":
        raise ValueError(f"cannot export through a link: {out}")
    if not args.replace and out.is_file():
        if out.read_bytes() != content:
            raise FileExistsError(f"{out} holds other captions, add --replace to overwrite them")
    else:
        with replacing(out) as temporary:
            temporary.write_bytes(content)
    if args.export == "srt" and any(caption.words for caption in items):
        print("Note: SRT cannot hold word times. Use --export vtt to keep them.")
    return console.report([], f"{len(items)} captions exported to {out}")


def _captions(args: argparse.Namespace) -> int:
    if args.file is not None and args.export:
        raise ValueError("--export uses saved captions, omit the input file")
    if args.language is not None and not args.export:
        raise ValueError("--language needs --export")
    if args.export and caption_edit.requested(args):
        raise ValueError("--export cannot be used with --shift, --scale or --merge, change the captions first")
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
    duration = film_length(args.project_dir)
    problems += captions.timing_problems(items, duration)
    for note in caption_notes(args.project_dir, items):
        console.warning(note)
    if args.export and not problems:
        return _export(args, items, duration)
    if source is not None and not problems:
        if not args.replace and target.is_file() and captions.load(target) != items:
            raise FileExistsError(f"{target} holds other captions, add --replace to overwrite them")
        captions.save(target, items)
        return console.report([], f"{len(items)} captions imported to {target}")
    return console.report(problems, f"{len(items)} captions have correct times")


def register(commands: Commands) -> None:
    command = commands.add_parser("captions", help="import, check or export captions")
    command.add_argument("project_dir", type=Path)
    command.add_argument(
        "file", type=Path, nargs="?", help=".srt, .vtt or .ass file (default: check data/captions.json)"
    )
    command.add_argument("--export", choices=("srt", "vtt"), help="save checked captions in the project out folder")
    command.add_argument("--language", help="add a language code such as pl to the exported file name")
    command.add_argument("--replace", action="store_true", help="overwrite other captions on import or export")
    caption_edit.add_options(command)
    command.set_defaults(handler=_captions)
