from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.cli.columns import printable, size_text
from reelskit.project import leftovers, workspace
from reelskit.project.leftovers import Found, Item, Leftover
from reelskit.shell import quoted
from reelskit.work_folder import State

UNITS = {"h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}
_AGE = re.compile(r"([1-9]\d{0,3})([hdw])")
SHOWN_PREVIEWS = 10


class Age(NamedTuple):
    text: str
    length: timedelta


def _age(text: str) -> Age:
    """Argument type for the time since the last change."""
    match = _AGE.fullmatch(text)
    if match is None:
        raise argparse.ArgumentTypeError(f"must be a number with h, d or w, such as 12h, 7d or 2w, not '{text}'")
    return Age(text, int(match[1]) * UNITS[match[2]])


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _total(items: Sequence[Item]) -> str:
    return size_text(sum(item.bytes for item in items))


def _since(changed_at: datetime) -> str:
    """Say how long ago something changed, in the largest unit that fits."""
    hours, rest = divmod(max(0, round((datetime.now(UTC) - changed_at).total_seconds())), 3600)
    if hours >= 48:
        return f"{hours // 24} days ago"
    if hours:
        return f"{_count(hours, 'hour')} ago"
    return f"{rest // 60} min ago" if rest >= 60 else "just now"


def _largest_first[T: Item](items: Sequence[T]) -> list[T]:
    return sorted(items, key=lambda item: (-item.bytes, str(item.path)))


def _older[T: Item](items: Sequence[T], age: Age | None) -> tuple[T, ...]:
    limit = datetime.now(UTC) - age.length if age else None
    return tuple(item for item in items if limit is None or item.changed_at <= limit)


def _wanted(found: Found, age: Age | None) -> Found:
    """Keep the leftovers and the previews that are old enough."""
    projects = (replace(project, previews=_older(project.previews, age)) for project in found.projects)
    return replace(found, leftovers=_older(found.leftovers, age), projects=tuple(projects))


def _leftover_text(items: Sequence[Leftover]) -> str:
    """List the folders of the kit and their total size. A folder without a marker is only counted."""
    own = _largest_first([item for item in items if item.state is not State.NO_MARKER])
    rows = [(size_text(item.bytes), _since(item.changed_at), item.state, printable(str(item.path))) for item in own]
    parts = [console.table(("Size", "Last change", "State", "Temporary folder"), rows)] if rows else []
    stopped = [item for item in own if item.state is State.STOPPED]
    parts.append(f"Left behind by stopped commands: {_count(len(stopped), 'folder')}, {_total(stopped)}.")
    if used := [item for item in own if item.state is State.IN_USE]:
        parts.append(f"In use by a running command, so they stay: {_count(len(used), 'folder')}, {_total(used)}.")
    if others := [item for item in own if item.state is State.OTHER_COMPUTER]:
        parts.append(_others_text(others))
    if unknown := [item for item in items if item.state is State.NO_MARKER]:
        parts.append(_unknown_text(unknown))
    return "\n".join(parts)


def _others_text(items: Sequence[Leftover]) -> str:
    return (
        f"Made on another computer, so they stay: {_count(len(items), 'folder')}, {_total(items)}.\n"
        "A command can still run there. Run `reels clean` on that computer, or delete them yourself."
    )


def _unknown_text(items: Sequence[Leftover]) -> str:
    places = ", ".join(printable(str(place)) for place in dict.fromkeys(item.path.parent for item in items))
    return (
        f"Without a valid marker, so they stay: {_count(len(items), 'folder')}, {_total(items)}, in {places}.\n"
        "They come from an older version, or somebody made or renamed them. Look into them and delete them yourself."
    )


def _kept_text(found: Found) -> str:
    """Show what is never deleted: the sources, the films and the previews of every project."""
    rows = [
        (printable(kept.name), size_text(kept.sources_bytes), size_text(kept.results_bytes), _total(kept.previews))
        for kept in found.projects
    ]
    if found.assets:
        rows.append((found.assets.path.as_posix(), size_text(found.assets.bytes), "-", "-"))
    if not rows:
        return "No projects here."
    return "Never deleted, only for your information:\n" + console.table(
        ("Project", "Sources", "Films and other results", "Previews"), rows
    )


def _preview_text(previews: Sequence[Item]) -> str:
    """List the largest previews. A person deletes them, because they have no marker."""
    shown = _largest_first(previews)[:SHOWN_PREVIEWS]
    rows = [(size_text(item.bytes), _since(item.changed_at), printable(str(item.path))) for item in shown]
    rest = len(previews) - len(shown)
    more = f"\n... and {rest} more, see them all with --json" if rest else ""
    return "Files that look like previews. Look at them before you delete them:\n" + (
        console.table(("Size", "Last change", "Preview"), rows) + more
    )


def _text(found: Found) -> str:
    previews = [item for kept in found.projects for item in kept.previews]
    parts = [_leftover_text(found.leftovers), _kept_text(found), *([_preview_text(previews)] if previews else [])]
    return "\n\n".join(parts)


def _repeated(args: argparse.Namespace) -> str:
    """Return the same command with ``--yes``."""
    parts = ["reels clean", *(quoted(folder) for folder in args.folder)]
    if args.projects_root != workspace.PROJECTS:
        parts.append(f"--projects-root {quoted(args.projects_root)}")
    if args.older_than:
        parts.append(f"--older-than {args.older_than.text}")
    return " ".join([*parts, "--yes"])


def _delete(items: Sequence[Leftover]) -> int:
    """Delete one folder after the other, and name the ones that another program holds."""
    deleted, problems = [], []
    for item in items:
        try:
            if leftovers.delete(item.path):
                deleted.append(item)
        except OSError as error:
            problems.append(f"cannot delete {item.path}: {error.strerror or error}")
    console.provide(deleted=[item.path for item in deleted], deleted_bytes=sum(item.bytes for item in deleted))
    if deleted or not problems:
        console.success(f"deleted {_count(len(deleted), 'folder')}, {_total(deleted)}")
    for problem in problems:
        console.failure(problem)
    return 1 if problems else 0


def _clean(args: argparse.Namespace) -> int:
    """Show everything first, also with ``--yes``."""
    found = _wanted(leftovers.find(args.projects_root, args.folder), args.older_than)
    stopped = _largest_first([item for item in found.leftovers if item.state is State.STOPPED])
    values = {"leftovers": found.leftovers, "projects": found.projects, "assets": found.assets}
    console.show(_text(found) + "\n", **values, deleted=[], deleted_bytes=0)
    if not stopped:
        console.show("There is nothing to delete.")
    elif not args.yes:
        size = f"{_count(len(stopped), 'folder')}, {_total(stopped)}"
        console.show(f"Nothing is deleted yet. To delete what stopped commands left ({size}): `{_repeated(args)}`")
    return _delete(stopped) if stopped and args.yes else 0


def register(commands: Commands) -> None:
    clean = commands.add_parser("clean", help="list and delete temporary folders that stopped commands left behind")
    clean.add_argument(
        "folder", type=Path, nargs="*", help="also look in this folder, for a film that you saved there with --out"
    )
    clean.add_argument(
        "--projects-root", type=Path, default=workspace.PROJECTS, help="folder with projects (default: work/projects)"
    )
    clean.add_argument(
        "--older-than", type=_age, metavar="AGE", help="only what did not change for this time, such as 12h, 7d or 2w"
    )
    clean.add_argument("--yes", action="store_true", help="delete the folders with the state stopped")
    clean.set_defaults(handler=_clean)
