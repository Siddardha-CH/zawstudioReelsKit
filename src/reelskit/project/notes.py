from __future__ import annotations

import re
import textwrap
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelskit.delivery.review_page import LONGEST_FILM_S, NOTES_VERSION, SCENE_TEXT_LENGTH
from reelskit.project.captions import clock
from reelskit.schema import build, read_object
from reelskit.standards import MAX_NOTE_LENGTH, MAX_NOTES

MAX_FILE_BYTES = 4_000_000
MAX_MESSAGE_LENGTH = 300
SHORTEST_ROW = 10
KINDS = ("scene", "caption", "part")
JOINERS = "\u200c\u200d\ufe0e\ufe0f"
INVISIBLE = frozenset({"Cc", "Cf", "Cs"})
_EMPTY = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u3164\ufe00-\ufe0d\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]"
)
_HIDDEN_ROW = re.compile(f"([{JOINERS}]{{2}})[{JOINERS}]+")


@dataclass(frozen=True, slots=True)
class Note:
    """One remark. ``scene`` is None between two scenes."""

    second: float
    text: str
    scene: int | None = None
    scene_text: str = ""

    def __post_init__(self) -> None:
        if not 0 <= self.second <= LONGEST_FILM_S:
            raise ValueError(f"second must be from 0 to {LONGEST_FILM_S}")
        if not self.text.strip():
            raise ValueError("text is empty")
        if len(self.text) > MAX_NOTE_LENGTH or len(self.scene_text) > SCENE_TEXT_LENGTH:
            limits = f"text up to {MAX_NOTE_LENGTH} characters and scene_text up to {SCENE_TEXT_LENGTH}"
            raise ValueError(f"is too long, it can have {limits}")


@dataclass(frozen=True, slots=True)
class Notes:
    """The file saved by a review page. ``film`` is the short name of the exact film the notes are about."""

    version: int
    project: str
    film: str
    kind: str
    notes: tuple[Note, ...]

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of: {', '.join(KINDS)}")


def _visible(line: str) -> str:
    """Remove characters that show nothing. Letters and emoji need up to two joiners, a longer row hides a message."""
    kept = "".join(char for char in line if char in JOINERS or unicodedata.category(char) not in INVISIBLE)
    return _HIDDEN_ROW.sub(r"\1", _EMPTY.sub("", kept)).rstrip()


def clean(text: str) -> list[str]:
    """Return the lines without control and invisible characters, which can move the cursor or hide words."""
    lines = map(_visible, text.replace("\t", " ").splitlines())
    return [line for line in lines if line.strip(f"{JOINERS} ")]


def brief(text: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    """Put text from another person in one short line, without a row of spaces that pushes a word to the next one."""
    line = " ".join(" ".join(clean(text)).split())
    return line if len(line) <= limit else f"{line[:limit]}..."


def _read(path: Path) -> dict[str, Any]:
    """Refuse a file that is too large, too deep or too new before any of its notes is built."""
    if not path.is_file():
        raise FileNotFoundError(f"the file with notes does not exist: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        limit = f"{MAX_FILE_BYTES // 1_000_000} MB"
        raise ValueError(f"{path.name}: is larger than {limit}, so it is not a file with notes")
    try:
        raw = read_object(path)
    except RecursionError:
        raise ValueError(f"{path.name}: is not a file with notes, its values are nested too deeply") from None
    version, found = raw.get("version"), raw.get("notes")
    if isinstance(version, int) and version > NOTES_VERSION:
        raise ValueError(f"{path.name}: comes from a newer version of the kit, update the kit to read it")
    if isinstance(found, list) and len(found) > MAX_NOTES:
        raise ValueError(f"{path.name}: has {len(found)} notes, the limit is {MAX_NOTES}")
    return raw


def load(path: Path) -> Notes:
    """Read notes from another person. Nothing in the file is trusted, not even in the message about an error."""
    try:
        return build(Notes, _read(path), path.name)
    except ValueError as error:
        raise ValueError(brief(str(error))) from None


def saved_files(out: Path, name: str) -> list[Path]:
    """Return the notes of a project, the newest first. A browser adds a number to a name that is already taken."""
    found = [
        path for path in out.glob("*.json") if path.name.startswith(f"{name}.notes") and not path.name.startswith(".")
    ]
    return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)


def _heading(note: Note, kind: str) -> str:
    place = f"{kind} {note.scene}" if note.scene is not None else f"between two {kind}s"
    return f"{clock(note.second)}, {place}"


def _quote(line: str, width: int | None) -> list[str]:
    """Cut the line before a terminal does, because the terminal would start the next row without a quote mark.

    A zero byte after each wide character makes it count as two, and two cells stay free for a cut between them.
    """
    if width is None:
        return [f"> {line}"]
    counted = "".join(f"{char}\0" if unicodedata.east_asian_width(char) in {"W", "F"} else char for char in line)
    rows = textwrap.wrap(counted, max(width - 4, SHORTEST_ROW), break_on_hyphens=False)
    return ["> " + row.replace("\0", "") for row in rows]


def describe(notes: Notes, width: int | None = None) -> list[str]:
    """Return the notes in the order of the film. Every line that another person wrote starts with a quote mark.

    ``width`` is the number of columns of a terminal. Without it no line is cut, so a program gets the exact text.
    """
    lines: list[str] = []
    for note in sorted(notes.notes, key=lambda note: note.second):
        shown = brief(note.scene_text)
        quotes = [f'shows: "{shown}"'] if shown else []
        quotes += clean(note.text) or ["(only invisible characters)"]
        lines += ["", _heading(note, notes.kind), *(row for line in quotes for row in _quote(line, width))]
    return lines
