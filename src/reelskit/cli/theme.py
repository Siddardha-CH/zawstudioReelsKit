from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.project import theme
from reelskit.project.design_tokens import FILE_FORM, FONT
from reelskit.project.workspace import THEME
from reelskit.schema import SpecError

ADD_FILE = f"add {FILE_FORM} to it in theme.json"


def _files(source: theme.Theme) -> dict[str, str]:
    return {source.film_name(token): token.file for token in source.tokens if token.file}


def _values(imported: theme.Theme) -> list[dict[str, object]]:
    """Return what ``--json`` tells about each token. A token without a CSS variable has an empty one."""
    return [
        {"name": name, "type": kind, "variable": variable, "value": token.value, "file": token.file}
        for (name, kind, variable, _), token in zip(imported.rows(), imported.tokens, strict=True)
    ]


def _warn_about_files(imported: theme.Theme) -> None:
    """Name the fonts and logos that need a file. An export from a design tool has no paths of this repository."""
    root, files = Path.cwd(), _files(imported)
    for note in imported.missing_files(root):
        console.warning(note)
    for name in (imported.film_name(token) for token in imported.tokens if token.kind == FONT and not token.file):
        console.warning(f"{name} has no font file, so film.json cannot use it: {ADD_FILE}")
    for name, file in _files(theme.load(root)).items() if not theme.problems(root) else ():
        if name not in files:
            console.warning(f"the old theme had the file {file} for {name}, the new one has none: {ADD_FILE}")


def _import(args: argparse.Namespace) -> int:
    source: Path = args.file
    target = Path.cwd() / THEME
    if not source.is_file():
        raise FileNotFoundError(f"no such file: {source}, give the JSON file that your design tool exported")
    try:
        imported = theme.read(source)
    except SpecError as error:
        return console.report(error.problems, "")
    table = console.table(("film.json", "type", "film page", "value"), imported.rows())
    console.show(table, tokens=_values(imported))
    for note in (*imported.skipped, *imported.shared_variables()):
        console.warning(note)
    if target.is_file() and not args.replace and target.read_bytes() != source.read_bytes():
        raise FileExistsError(f"{THEME.as_posix()} holds another theme, add --replace to overwrite it")
    _warn_about_files(imported)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    console.success(f"{len(imported.tokens)} values imported to {THEME.as_posix()}")
    return 0


def register(commands: Commands) -> None:
    group = commands.add_parser("theme", help="brand colors, fonts, sizes and logos in work/assets/brand/theme.json")
    actions = group.add_subparsers(dest="action", required=True)
    load = actions.add_parser("import", help="check a design tokens file and use it as the theme")
    load.add_argument("file", type=Path, help="JSON file in the Design Tokens (DTCG) format")
    load.add_argument("--replace", action="store_true", help="overwrite another theme")
    load.set_defaults(handler=_import)
