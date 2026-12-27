from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.defaults import FILE_NAME, SETTINGS, Value, load
from reelskit.delivery.settings import default_for, problems, read_json
from reelskit.project.results import results_place
from reelskit.schema import SpecError

IN_PROJECT = ("platform", "quality")
NOT_SET = {"output": "out/ in every project"}


def _of_project(project: Path) -> dict[str, Value]:
    """Return the values that a project sets in its own file, and the folder that its results go to."""
    if not project.is_dir():
        raise FileNotFoundError(f"no such project: {project}")
    config = read_json(project / "data" / "reel.json")
    if found := problems(config):
        raise SpecError([f"reel.json: {problem}" for problem in found])
    return {name: default_for(config, name) for name in IN_PROJECT}


def _shown(name: str, value: Value) -> str:
    return NOT_SET.get(name, "not set") if value.value is None else str(value.value)


def _table(values: Mapping[str, Value], files: tuple[Path, ...]) -> str:
    rows = [(name, _shown(name, value), value.source, SETTINGS[name].purpose) for name, value in values.items()]
    read = f"Read from {', '.join(map(str, files))}." if files else f"There is no {FILE_NAME} here or in your folder."
    order = f"A command option wins over a project file, and a project file wins over {FILE_NAME}."
    return f"{console.table(('Setting', 'Value', 'Source', 'What it is'), rows)}\n\n{read}\n{order}"


def _config(args: argparse.Namespace) -> int:
    defaults = load()
    values = dict(defaults.values)
    if args.project_dir is not None:
        values |= _of_project(args.project_dir)
        values["output"] = Value(results_place(args.project_dir), values["output"].source)
    console.show(_table(values, defaults.files), settings=values, config_files=defaults.files)
    return 0


def register(commands: Commands) -> None:
    config = commands.add_parser("config", help=f"show your defaults from {FILE_NAME} and where each value comes from")
    config.add_argument("project_dir", type=Path, nargs="?", help="also use the file of this project")
    config.set_defaults(handler=_config)
