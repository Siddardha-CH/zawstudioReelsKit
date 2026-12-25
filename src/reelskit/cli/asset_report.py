from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.project import asset_report, workspace
from reelskit.project.asset_report import Asset, AssetReport

SHORT_LIST = 20


def _size(assets: Sequence[Asset]) -> str:
    size = asset_report.total_size(assets)
    if size < 1e3:
        return f"{size} B"
    return f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.1f} kB"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _users(report: AssetReport, asset: Asset) -> str:
    certain, maybe = report.usage[asset.path]
    return ", ".join([*sorted(certain), *(f"maybe {user}" for user in sorted(maybe))]) or "nobody"


def _section(title: str, headers: Sequence[str], rows: Sequence[Sequence[str]], total: int) -> str:
    text = f"{title}\n\n{console.table(headers, rows)}\n"
    if hidden := total - len(rows):
        text += f"... and {_count(hidden, 'more file')}, add --all to see everything\n"
    return text


def _groups(report: AssetReport, title: str, groups: Sequence[Sequence[Asset]], limit: int) -> list[str]:
    """Describe groups of files. Only the first group can be cut, because a file says nothing without its partner."""
    rows = [
        (str(number), _size([asset]), asset.path, _users(report, asset))
        for number, group in enumerate(groups, 1)
        for asset in group
    ]
    if not rows:
        return []
    cut = rows[limit][0] if limit < len(rows) else ""
    shown = [row for row in rows[:limit] if row[0] != cut or cut == "1"]
    title = f"{title} ({_count(len(groups), 'group')})"
    return [_section(title, ("Group", "Size", "File", "Used by"), shown, len(rows))]


def _files(title: str, assets: Sequence[Asset], limit: int, report: AssetReport | None = None) -> list[str]:
    """Describe a list of files. With a report it also says who can use each one."""
    headers = ("Size", "File", "Used by") if report else ("Size", "File")
    rows = [
        (_size([asset]), asset.path, _users(report, asset)) if report else (_size([asset]), asset.path)
        for asset in assets[:limit]
    ]
    title = f"{title} ({_count(len(assets), 'file')}, {_size(assets)})"
    return [_section(title, headers, rows, len(assets))] if rows else []


def _values(report: AssetReport, assets: Sequence[Asset]) -> list[dict[str, object]]:
    """Return what ``--json`` tells about each file."""
    return [
        {
            "file": asset.path,
            "bytes": asset.size,
            "used_by": sorted(report.usage[asset.path].certain),
            "maybe_used_by": sorted(report.usage[asset.path].maybe),
        }
        for asset in assets
    ]


def _report(args: argparse.Namespace) -> int:
    report = asset_report.search(Path.cwd(), args.projects_root)
    for problem in dict.fromkeys(report.problems):
        console.warning(problem)
    if not report.assets:
        console.warning(f"found no assets, run the command in the folder that holds {workspace.ASSETS.as_posix()}/")
        return 0
    if not report.projects:
        console.warning(
            f"found no projects in {workspace.PROJECTS.as_posix()}/, so the assets look unused. "
            "Add --projects-root with the folder that holds your projects"
        )
    limit = len(report.assets) if args.all else SHORT_LIST
    title = "Maybe used, named only in part or by an earlier version of a film"
    sections = [
        *_groups(report, "Equal files", report.equal, limit),
        *_groups(report, "Pictures that look the same, compare them yourself", report.similar, limit),
        *_files(title, report.maybe_used, limit, report),
        *_files("Not used", report.unused, limit),
    ]
    values = {
        "equal": [_values(report, group) for group in report.equal],
        "similar": [_values(report, group) for group in report.similar],
        "maybe_used": _values(report, report.maybe_used),
        "unused": _values(report, report.unused),
    }
    if sections:
        console.show("\n".join(sections), **values)
    else:
        console.provide(**values)
    console.show(
        "Nothing was deleted. Look at a file before you delete it: a film that is packed, "
        "in another folder (--projects-root) or on another computer can still use it."
    )
    total = f"{_count(len(report.assets), 'asset')} ({_size(report.assets)})"
    console.success(f"compared {total}, searched {_count(report.projects, 'project')}")
    return 0


def register(actions: Commands) -> None:
    command = actions.add_parser("report", help="list equal, similar and unused assets, without deleting anything")
    command.add_argument("--all", action="store_true", help=f"show more than the first {SHORT_LIST} lines of a list")
    command.add_argument("--projects-root", type=Path, help="one more folder with projects that use the assets")
    command.set_defaults(handler=_report)
