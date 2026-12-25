from __future__ import annotations

import argparse
import contextlib
from pathlib import Path

from reelskit import ci, doctor
from reelskit.agents.skills import require_repository
from reelskit.cli import console
from reelskit.cli.arguments import Commands


def _ci(args: argparse.Namespace) -> int:
    root = require_repository("reels ci", Path.cwd())
    with contextlib.chdir(root):
        results = ci.run(root, include_tests=not args.skip_tests)
    console.provide(checks=results)
    for result in results:
        console.row(result.ok, result.name, result.message)
    failed = [result.name for result in results if not result.ok]
    print(console.status(not failed, f"CI: failed checks: {', '.join(failed)}" if failed else "CI: all checks passed"))
    return 1 if failed else 0


def _doctor(_: argparse.Namespace) -> int:
    findings = doctor.examine(Path.cwd())
    ready = doctor.ready_engines(findings)
    console.provide(checks=findings, ready_engines=ready)
    for finding in findings:
        if finding.optional and not finding.ok:
            print(f"[--] {finding.name}: {finding.message}, optional\n       Install: {finding.fix}")
            continue
        print(console.status(finding.ok, f"{finding.name}: {finding.message}"))
        if not finding.ok:
            print(f"       Fix: {finding.fix}")
    print(console.status(bool(ready), f"ready engines: {', '.join(ready) or 'none'}"))
    return 0 if ready else 1


def register(commands: Commands) -> None:
    examine = commands.add_parser("doctor", help="check what this computer needs to render films")
    examine.set_defaults(handler=_doctor)

    command = commands.add_parser("ci", help="run the CI checks locally (the same as in GitHub Actions)")
    command.add_argument("--skip-tests", action="store_true", help="skip the unit tests")
    command.set_defaults(handler=_ci)
