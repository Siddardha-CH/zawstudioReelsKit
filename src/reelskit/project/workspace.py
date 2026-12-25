"""Layout of the private, git-ignored ``work`` folder."""

from __future__ import annotations

from pathlib import Path

from reelskit.project.assets import FOLDERS, KINDS

WORK = Path("work")
PROJECTS = WORK / "projects"
ASSETS = WORK / "assets"
THEME = ASSETS / "brand" / "theme.json"
EVENTS = WORK / "analytics" / "events.jsonl"


def prepare(root: Path) -> None:
    (root / PROJECTS).mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        (root / ASSETS / FOLDERS.get(kind, kind)).mkdir(parents=True, exist_ok=True)
