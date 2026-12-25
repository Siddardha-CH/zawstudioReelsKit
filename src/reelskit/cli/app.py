from __future__ import annotations

import argparse
import sys

from reelskit import __version__
from reelskit.cli import (
    agents,
    assets,
    beats,
    captions,
    console,
    cover,
    delivery,
    flashing,
    integrations,
    overview,
    preview_image,
    project,
    quality,
    render,
    review,
    theme,
    versions,
    wave,
)
from reelskit.cli import credits as film_credits

COMMAND_GROUPS = (
    project,
    overview,
    delivery,
    captions,
    beats,
    render,
    versions,
    flashing,
    wave,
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
    print(f"reels {__version__}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reels", description="Tools for vertical 9:16 reels (ZAWStudio Reels Kit).")
    commands = parser.add_subparsers(dest="command", required=True)
    for group in COMMAND_GROUPS:
        group.register(commands)
    commands.add_parser("version", help="show the version").set_defaults(handler=_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Output is forced to UTF-8 because Windows consoles may default to cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        code: int = args.handler(args)
    except KeyboardInterrupt:
        console.warning("stopped by the user")
        return 130
    except (RuntimeError, ValueError, OSError) as error:
        console.failure(str(error))
        return 2
    return code
