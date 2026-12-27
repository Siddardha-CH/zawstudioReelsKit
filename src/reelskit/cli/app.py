from __future__ import annotations

import argparse
import sys
from functools import partial

from reelskit import __version__, defaults
from reelskit.cli import (
    agents,
    assets,
    batch,
    beats,
    captions,
    clean,
    completion,
    config,
    console,
    cover,
    cut,
    delivery,
    export,
    flashing,
    footage,
    integrations,
    loop,
    overview,
    preview_image,
    project,
    quality,
    render,
    review,
    schema,
    sfx,
    theme,
    versions,
    watch,
    wave,
)
from reelskit.cli import credits as film_credits
from reelskit.cli.json_output import Parser, print_json, take_option

COMMAND_GROUPS = (
    project,
    schema,
    overview,
    clean,
    config,
    delivery,
    captions,
    beats,
    cut,
    footage,
    render,
    watch,
    export,
    batch,
    versions,
    loop,
    flashing,
    wave,
    sfx,
    cover,
    preview_image,
    review,
    agents,
    assets,
    theme,
    film_credits,
    integrations,
    quality,
)


def _version(_: argparse.Namespace) -> int:
    console.show(f"reels {__version__}", version=__version__)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser: argparse.ArgumentParser = Parser(
        prog="reels", description="Tools for vertical 9:16 reels (ZAWStudio Reels Kit)."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for group in COMMAND_GROUPS:
        group.register(commands)
    completion.register(commands, parser)
    commands.add_parser("version", help="show the version").set_defaults(handler=_version)
    return parser


def _run(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        for note in defaults.load().warnings:
            console.warning(note)
        with console.cue_warnings():
            code: int = args.handler(args)
    except KeyboardInterrupt:
        console.warning("stopped by the user")
        return 130
    except (RuntimeError, ValueError, OSError) as error:
        console.error(error)
        return 2
    return code


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Output is forced to UTF-8 because Windows consoles may default to cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    as_json, arguments = take_option(sys.argv[1:] if argv is None else argv)
    command = partial(_run, arguments)
    return print_json(command) if as_json else command()
