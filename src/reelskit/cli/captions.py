from __future__ import annotations

import argparse
import os
from pathlib import Path

from reelskit.cli import caption_edit, console, spoken_captions
from reelskit.cli.arguments import Commands
from reelskit.delivery.output import replacing
from reelskit.project import caption_formats, captions
from reelskit.project.config import caption_notes, film_length
from reelskit.shell import quoted


def _export(args: argparse.Namespace, items: list[captions.Caption], duration: float | None) -> int:
    project: Path = args.project_dir
    name = os.path.basename(os.path.abspath(project))
    if args.language is not None:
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


def _read_file(source: Path) -> caption_formats.Parsed:
    text, encoding = captions.decode(source.read_bytes())
    if encoding != "UTF-8":
        print(f"Note: {source.name} was read as {encoding}. Check the special characters.")
    return caption_formats.parse(text, source.suffix)


def _read(args: argparse.Namespace, target: Path) -> caption_formats.Parsed | None:
    """Return the chosen captions and the problems of their source, or None when a speech model was refused."""
    if args.from_audio is not None:
        heard = spoken_captions.listen(args, target)
        return None if heard is None else (heard, [])
    if args.file is not None:
        return _read_file(args.file)
    items = captions.load(target)
    return items, captions.text_problems(items)


def _save(args: argparse.Namespace, target: Path, items: list[captions.Caption], problems: list[str]) -> int:
    if not args.replace and target.is_file() and captions.load(target) != items:
        raise FileExistsError(f"{target} holds other captions, add --replace to overwrite them")
    if backup := captions.save(target, items):
        console.success(f"copy of the old captions saved: {backup}")
    summary = f"{len(items)} captions imported to {target}"
    if problems:
        console.success(summary)
    return console.report(problems, summary)


def _captions(args: argparse.Namespace) -> int:
    if args.export and (args.file is not None or args.from_audio is not None):
        raise ValueError("--export uses saved captions, omit the input file and --from-audio")
    if args.export and caption_edit.requested(args):
        raise ValueError("--export cannot be used with --shift, --scale or --merge, change the captions first")
    data = args.project_dir / "data"
    if not data.is_dir():
        raise FileNotFoundError(f"no such project: {args.project_dir}")
    spoken_captions.refuse_wrong_options(args)
    target: Path = data / captions.FILE_NAME
    is_import = args.file is not None or args.from_audio is not None
    if not is_import and not target.is_file():
        command = f"reels captions {quoted(args.project_dir)} <file>"
        raise FileNotFoundError(f"no {target}, import an SRT, WebVTT or ASS file first: {command}")
    if caption_edit.requested(args):
        return caption_edit.run(args, target)
    read = _read(args, target)
    if read is None:
        return 1
    items, problems = read
    console.provide(captions=len(items))
    duration = film_length(args.project_dir)
    problems += captions.timing_problems(items, duration)
    for note in caption_notes(args.project_dir, items):
        console.warning(note)
    if args.export and not problems:
        return _export(args, items, duration)
    if args.from_audio is not None or (is_import and not problems):
        return _save(args, target, items, problems)
    return console.report(problems, f"{len(items)} captions have correct times")


def register(commands: Commands) -> None:
    command = commands.add_parser("captions", help="import, check or export captions, also from a recording")
    command.add_argument("project_dir", type=Path)
    command.add_argument(
        "file", type=Path, nargs="?", help=".srt, .vtt or .ass file (default: check data/captions.json)"
    )
    command.add_argument("--export", choices=("srt", "vtt"), help="save checked captions in the project out folder")
    command.add_argument("--replace", action="store_true", help="overwrite other captions on import or export")
    spoken_captions.add_options(command)
    caption_edit.add_options(command)
    command.set_defaults(handler=_captions)
