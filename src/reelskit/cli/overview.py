from __future__ import annotations

import argparse
import json
import shutil
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from reelskit.ci import EXAMPLES
from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.cli.columns import printable, shorten, width
from reelskit.project import overview, workspace
from reelskit.project.overview import Outcome, Project

HEADERS = ("Name", "Engine", "Length", "Last render", "Last check", "Platform")
UNKNOWN = "-"
NEVER = "never"
OLD = ", old"
WINDOW = (80, 24)
MIN_NAME = 12
MAX_REASON = 160


def record_check(project: Path, problems: Sequence[str]) -> None:
    """Save the result for ``reels list``. A read-only folder does not turn a good check into a failed command."""
    try:
        overview.record_check(project, problems)
    except OSError as error:
        console.warning(f"the result is not saved for `reels list`: cannot write {workspace.EVENTS}: {error.strerror}")


def _name(project: Project) -> str:
    """Show the folder of an example, because a project of your own can have the same name."""
    return printable(project.folder if Path(project.folder).parent == EXAMPLES else project.name)


def _result(outcome: Outcome | None) -> str:
    if outcome is None:
        return NEVER
    text = f"{outcome.at.astimezone():%Y-%m-%d}" if outcome.result == "finished" else outcome.result
    return f"{text}{OLD}" if outcome.outdated else text


def _cells(project: Project) -> list[str]:
    return [
        project.engine or UNKNOWN,
        UNKNOWN if project.length_s is None else f"{round(project.length_s, 1):g} s",
        _result(project.render),
        _result(project.check) if project.problem is None else project.status,
        project.platform or UNKNOWN,
    ]


def _table(projects: Sequence[Project]) -> str:
    """Give the names the space that the other columns leave in the window, or in 80 columns outside of a terminal."""
    cells = [_cells(project) for project in projects]
    used = sum(max(map(width, column)) + console.GAP for column in zip(HEADERS[1:], *cells, strict=True))
    limit = max(MIN_NAME, shutil.get_terminal_size(WINDOW).columns - 1 - used)
    rows = [[shorten(_name(project), limit), *line] for project, line in zip(projects, cells, strict=True)]
    return console.table(HEADERS, rows)


def _quoted(path: str) -> str:
    return f'"{path}"' if " " in path else path


def _notes(project: Project) -> Iterator[tuple[str, str]]:
    """Return a stable code and a text for everything that needs a person."""
    name, check, render = _name(project), project.check, project.render
    if project.problem is not None:
        yield "project.damaged", f"{name}: {shorten(project.problem, MAX_REASON)}"
        return
    if check and check.result == "failed" and not check.outdated:
        command = f"reels check {_quoted(project.folder)}"
        yield "project.check_failed", f"{name}: {check.detail} in the last check, run `{command}`"
    if render and render.result == "failed" and not render.outdated:
        yield "project.render_failed", f"{name}: the last render failed: {render.detail}"


def _print_json(projects: Sequence[Project], notes: Sequence[tuple[str, str]]) -> None:
    result = {
        "ok": True,
        "messages": [{"level": "warning", "code": code, "text": text} for code, text in notes],
        "files": [],
        "data": {"projects": [asdict(project) | {"status": project.status} for project in projects]},
    }
    print(json.dumps(result, ensure_ascii=False, default=datetime.isoformat))


def _print_text(projects: Sequence[Project], notes: Sequence[tuple[str, str]]) -> None:
    if projects:
        print(_table(projects))
    if any(outcome.outdated for project in projects for outcome in (project.render, project.check) if outcome):
        print("\nold: the project changed after this render or check, so do it again.")
    for _, text in notes:
        console.warning(printable(text))


def _explain_empty_list(home: Path, found: Sequence[Project]) -> None:
    if not found:
        tip = "`reels init my-first-film`, or open a terminal in the folder that holds work/"
        if home != workspace.PROJECTS:
            tip = f"`reels init my-first-film --projects-root {_quoted(home.as_posix())}`"
        print(f"No projects in {home.as_posix()}. Create one with {tip}.")
        return
    print(f"No failed projects in {len(found)}.")
    if unchecked := sum(project.status != "passed" for project in found):
        print(f"{unchecked} of them have no valid check, run `reels list` to see them.")


def _list(args: argparse.Namespace) -> int:
    """Show the list. It ends with 0 also when a project has a problem, because `reels check` is the judge."""
    homes = dict.fromkeys([args.projects_root, *([EXAMPLES] if args.examples else [])])
    found = overview.ordered(overview.read_projects(homes), args.sort)
    projects = [project for project in found if not args.failed or project.status in ("damaged", "failed")]
    notes = [note for project in projects for note in _notes(project)]
    if args.examples and not EXAMPLES.is_dir():
        notes.append(
            ("examples.missing", "no examples/ here: they are in the main folder of a clone of the repository")
        )
    if args.json:
        _print_json(projects, notes)
        return 0
    if not projects:
        _explain_empty_list(args.projects_root, found)
    _print_text(projects, notes)
    return 0


def register(commands: Commands) -> None:
    command = commands.add_parser("list", help="list the projects with their last render and check")
    command.add_argument(
        "--projects-root", type=Path, default=workspace.PROJECTS, help="folder with projects (default: work/projects)"
    )
    command.add_argument("--examples", action="store_true", help="also show the shared samples in examples/")
    command.add_argument("--sort", choices=tuple(overview.ORDERS), default="name", help="order of the rows")
    command.add_argument("--failed", action="store_true", help="show only damaged and failed projects")
    command.add_argument("--json", action="store_true", help="print one JSON object instead of the table")
    command.set_defaults(handler=_list)
