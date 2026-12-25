from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.agents.skills import discover, require_repository
from reelskit.agents.sync import TARGETS, sync
from reelskit.cli import console
from reelskit.cli.arguments import Commands


def _list(_: argparse.Namespace) -> int:
    skills, problems = discover(require_repository("reels skills list", Path.cwd()))
    table = console.table(("Skill", "Description"), [(skill.name, skill.description[:70]) for skill in skills])
    console.show(table, skills=skills)
    return console.report(problems, f"{len(skills)} skills")


def _sync(args: argparse.Namespace) -> int:
    result = sync(args.agent, require_repository("reels skills sync", Path.cwd()))
    for destination in result.copied:
        console.success(f"copied: {destination}")
    for destination in result.removed:
        console.success(f"removed: {destination}")
    if TARGETS[args.agent] is None:
        console.success(f"{args.agent} reads .agents/skills directly, nothing to copy")
    return 0


def register(commands: Commands) -> None:
    group = commands.add_parser("skills", help="agent skills").add_subparsers(dest="action", required=True)
    group.add_parser("list", help="show the skills in .agents/skills").set_defaults(handler=_list)
    copy = group.add_parser("sync", help="copy the skills to the folder of an agent")
    copy.add_argument("--agent", default="claude-code", choices=sorted(TARGETS))
    copy.set_defaults(handler=_sync)
