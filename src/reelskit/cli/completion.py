"""Completion of commands, options, their values and projects in four shells.

The script holds a table of everything that the parser knows, so an answer never starts Python. A line of the table is
``place|word|help``. A place is a command, ``reels render``, one of its options, ``reels render --fps``, or the number
of an argument, ``reels render 1``. A word in angle brackets stands for something that is not a fixed word.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands

type Row = tuple[str, str, str]

PROJECT, PATH, TEXT, MANY = "<project>", "<path>", "<text>", "<many>"
MANY_ARGUMENTS = 9
"""Places in the table for an argument that takes several values."""
SCRIPTS = Path(__file__).parent / "shells"
SHELLS: dict[str, tuple[str, Callable[[str], str]]] = {
    "bash": ("reels.bash", lambda text: "'" + text.replace("'", r"'\''") + "'"),
    "zsh": ("reels.zsh", lambda text: "'" + text.replace("'", r"'\''") + "'"),
    "fish": ("reels.fish", lambda text: "    '" + text.replace("\\", r"\\").replace("'", r"\'") + "' \\"),
    "powershell": ("reels.ps1", lambda text: "'" + text.replace("'", "''") + "'"),
}
"""File with the code for a shell, and how that shell writes one line of the table."""


def _values(action: argparse.Action) -> list[str]:
    """Return what can follow an option or stand in the place of an argument."""
    if action.choices is not None:
        return [str(choice) for choice in action.choices]
    if action.type is not Path:
        return [TEXT]
    about_project = not action.option_strings and "project" in f"{action.dest} {action.help}"
    return [PROJECT, PATH] if about_project else [PATH]


def _help(action: argparse.Action) -> str:
    return " ".join(((action.help or "") % vars(action)).split())


def _option_rows(place: str, action: argparse.Action) -> Iterator[Row]:
    for name in action.option_strings:
        yield place, name, _help(action)
        if action.nargs != 0:
            many = [] if action.nargs in (None, 1, "?") else [MANY]
            yield from ((f"{place} {name}", value, "") for value in many + _values(action))


def _rows(parser: argparse.ArgumentParser, place: str) -> Iterator[Row]:
    position = 1
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            about = {choice.dest: _help(choice) for choice in action._choices_actions}
            for name, command in action.choices.items():
                yield place, name, about.get(name, "")
                yield from _rows(command, f"{place} {name}")
        elif action.option_strings:
            yield from _option_rows(place, action)
        else:
            count = 1 if action.nargs in (None, "?") else MANY_ARGUMENTS
            numbers = range(position, position + count)
            yield from ((f"{place} {number}", value, "") for number in numbers for value in _values(action))
            position += count


def build_script(parser: argparse.ArgumentParser, shell: str) -> str:
    """Return the script for a shell, in plain ASCII, because PowerShell reads other characters of a program wrong."""
    file, quote = SHELLS[shell]
    lines = [quote("|".join(row).encode("ascii", "replace").decode()) for row in _rows(parser, parser.prog)]
    if shell == "fish":
        lines[-1] = lines[-1].removesuffix(" \\")
    return (SCRIPTS / file).read_text(encoding="utf-8").replace("@TABLE@", "\n".join(lines))


def _completion(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Print the script. A line ends with ``\\n`` also on Windows, because bash does not accept anything else."""
    script = build_script(parser, args.shell)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(newline="\n")
    console.show(script.rstrip("\n"), script=script)
    return 0


def register(commands: Commands, parser: argparse.ArgumentParser) -> None:
    """Add the command. It needs the parser of the whole program, which has no other way to reach it."""
    completion = commands.add_parser("completion", help="print a script that completes reels commands with Tab")
    completion.add_argument("shell", choices=tuple(SHELLS), help="shell that loads the script")
    completion.set_defaults(handler=partial(_completion, parser))
