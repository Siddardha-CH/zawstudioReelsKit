from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from reelskit.agents import skills
from reelskit.project import assets, config, workspace
from reelskit.schema import SpecError

MIN_PYTHON = (3, 14)
EXAMPLES = Path("examples")


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    ok: bool
    message: str


def _run(command: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )


def check_python() -> CheckResult:
    major, minor = sys.version_info[:2]
    required = ".".join(map(str, MIN_PYTHON))
    return CheckResult("python", (major, minor) >= MIN_PYTHON, f"{major}.{minor} (requires {required}+)")


def check_tests(root: Path) -> CheckResult:
    completed = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], root)
    summary = (completed.stderr.strip().splitlines() or ["no output"])[-1]
    return CheckResult("tests", completed.returncode == 0, summary)


def check_compile(root: Path) -> CheckResult:
    completed = _run([sys.executable, "-m", "compileall", "-q", "src", "tests"], root)
    ok = completed.returncode == 0
    return CheckResult("compile", ok, "bytecode compiles cleanly" if ok else completed.stdout[-300:])


def check_skills(root: Path) -> CheckResult:
    found, problems = skills.discover(root)
    return CheckResult("skills", not problems, "; ".join(problems) or f"{len(found)} skills in .agents/skills")


def check_projects(root: Path) -> CheckResult:
    configs = [
        path for home in (workspace.PROJECTS, EXAMPLES) for path in sorted((root / home).glob("*/data/reel.json"))
    ]
    if not configs:
        return CheckResult("projects", True, "no projects in work/projects or examples (nothing to check)")
    folders = [path.parents[1] for path in configs]
    problems = [f"{folder.name}: {problem}" for folder in folders for problem in config.check_project(folder)]
    return CheckResult("projects", not problems, "; ".join(problems) or f"{len(folders)} checked, all follow the rules")


def check_assets(root: Path) -> CheckResult:
    """Check both manifests. Files in ``work`` can be missing, files of the examples cannot."""
    problems: list[str] = []
    count = 0
    for home, complete in ((workspace.ASSETS, False), (EXAMPLES / "assets", True)):
        try:
            records = assets.load_manifest(root / home)
        except SpecError as error:
            problems += error.problems
            continue
        problems += assets.verify(root / home, records, require_files=complete)
        count += len(records)
    message = f"{count} entries match the manifest" if count else "no manifest (nothing to check)"
    return CheckResult("assets", not problems, "; ".join(problems) or message)


def check_privacy(root: Path) -> CheckResult:
    """Fail when anything from the private work folder is tracked by git."""
    if not shutil.which("git"):
        return CheckResult("privacy", True, "git is not installed (nothing to check)")
    listed = _run(["git", "ls-files", "--", workspace.WORK.as_posix()], root)
    if listed.returncode != 0:
        return CheckResult("privacy", True, "not a git repository (nothing to check)")
    if tracked := listed.stdout.splitlines():
        return CheckResult("privacy", False, f"private files are tracked by git: {', '.join(tracked[:3])}")
    return CheckResult("privacy", True, "nothing from the work folder is tracked by git")


def run(root: Path, include_tests: bool = True) -> list[CheckResult]:
    return [
        check_python(),
        *([check_tests(root)] if include_tests else []),
        check_compile(root),
        check_skills(root),
        check_projects(root),
        check_assets(root),
        check_privacy(root),
    ]
