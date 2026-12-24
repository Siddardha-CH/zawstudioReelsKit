"""Print the changes waiting in changelog/, or move them to CHANGELOG.md under a new version."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
NAME = re.compile(rf"[\w-]+\.({'|'.join(SECTIONS).lower()})\.md")
MARKUP = re.compile(r"^\s*(#+|[-*+]) ", re.MULTILINE)
UNRELEASED = "## [Unreleased]\n"


def waiting(root: Path = ROOT) -> list[Path]:
    """Return the change files, which are all Markdown files in changelog/ except its README."""
    return sorted(path for path in (root / "changelog").glob("*.md") if path.name != "README.md")


def entry(path: Path) -> str:
    """Return the text of one change file as a list item."""
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ValueError(f"changelog/{path.name} is not saved as UTF-8") from None
    if not text:
        raise ValueError(f"changelog/{path.name} is empty")
    if MARKUP.search(text):
        raise ValueError(f"changelog/{path.name} must hold one entry as plain text, without a heading or a bullet")
    return f"- {' '.join(text.split())}\n"


def entries(files: list[Path]) -> str:
    """Return the changes as Markdown lists, one for each type of change."""
    found: dict[str, list[str]] = {}
    for path in files:
        name = NAME.fullmatch(path.name)
        if not name:
            raise ValueError(f"changelog/{path.name} needs a name like changelog/short-name.fixed.md")
        found.setdefault(name[1].capitalize(), []).append(entry(path))
    return "\n".join(f"### {name}\n\n{''.join(found[name])}" for name in SECTIONS if name in found)


def release(version: str, today: date, root: Path = ROOT) -> None:
    """Write the waiting changes under a new version heading and delete their files."""
    path = root / "CHANGELOG.md"
    changelog = path.read_text(encoding="utf-8")
    files = waiting(root)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"the version {version} does not look like 1.2.3")
    if f"## [{version}]" in changelog:
        raise ValueError(f"CHANGELOG.md already has the version {version}. Move late entries there by hand")
    if UNRELEASED not in changelog:
        raise ValueError("CHANGELOG.md has no [Unreleased] heading")
    if not files:
        raise ValueError("changelog/ has no changes to release")
    heading = f"{UNRELEASED}\n## [{version}] - {today.isoformat()}\n\n{entries(files)}"
    path.write_text(changelog.replace(UNRELEASED, heading, 1), encoding="utf-8", newline="\n")
    for file in files:
        file.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", help="for example 1.2.3; without it the changes are only printed")
    version = parser.parse_args().version
    try:
        if version:
            release(version, date.today())
        else:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            print(entries(waiting()) or "No changes are waiting.")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        print("Undo the unfinished release with: git restore CHANGELOG.md changelog", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
