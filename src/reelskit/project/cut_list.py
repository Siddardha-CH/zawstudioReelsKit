"""The cut list ``data/cuts.json``: the parts of the recordings that a clip keeps, in their order.

Every command that makes or changes a cut list uses this module, so the format has one place.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path
from typing import Any

from reelskit.project.assets import find_record, safe_relative_path
from reelskit.project.backup import write_file
from reelskit.schema import build, read_object
from reelskit.standards import MAX_CUT_SPEED, MIN_CUT_SPEED

FILE_NAME = "cuts.json"
CLIP_NAME = "cut-01.mp4"
TIME_DIGITS = 3
EXAMPLE = '{"cuts": [{"file": "video/talk.mp4", "from": 0, "to": 4.5}]}'


@dataclass(frozen=True, slots=True)
class Cut:
    """One part of a recording. ``from_`` and ``to`` are seconds from its start, ``note`` is for the reader."""

    file: str
    from_: float
    to: float
    speed: float = 1.0
    note: str = ""

    def __post_init__(self) -> None:
        if not _is_inside(self.file):
            raise ValueError(f"file must be a path in the project, for example video/talk.mp4, not '{self.file}'")
        if self.from_ < 0:
            raise ValueError(f"from must be 0 or more, not {self.from_:g}")
        if self.to <= self.from_:
            raise ValueError(f"to must be after from ({self.from_:g} s), not {self.to:g}")
        if not MIN_CUT_SPEED <= self.speed <= MAX_CUT_SPEED:
            raise ValueError(f"speed must be from {MIN_CUT_SPEED:g} to {MAX_CUT_SPEED:g}, not {self.speed:g}")

    def to_dict(self) -> dict[str, Any]:
        """Return the fields for the file. The usual speed and an empty note are left out."""
        from_, to, speed = map(_plain, (self.from_, self.to, self.speed))
        fields: dict[str, Any] = {"file": self.file.replace("\\", "/"), "from": from_, "to": to}
        if speed != 1:
            fields["speed"] = speed
        return fields | {"note": self.note} if self.note else fields


@dataclass(frozen=True, slots=True)
class CutList:
    cuts: tuple[Cut, ...]

    def __post_init__(self) -> None:
        if not self.cuts:
            raise ValueError("cuts is empty, add at least one part of a recording")


def _plain(number: float) -> float:
    """Write a whole number as ``2`` and not as ``2.0``, so that a list that was only read stays the same."""
    return int(number) if number == int(number) else number


def _is_inside(file: str) -> bool:
    try:
        return bool(safe_relative_path(file).parts)
    except ValueError:
        return False


def path_of(project_dir: Path) -> Path:
    return project_dir / "data" / FILE_NAME


def clip_of(project_dir: Path) -> Path:
    """Return the clip that `reels cut` makes from the list."""
    return project_dir / "video" / CLIP_NAME


def load(project_dir: Path) -> tuple[Cut, ...]:
    path = path_of(project_dir)
    if not path.is_file():
        raise FileNotFoundError(f"no {path}, write there which parts of a recording stay, for example {EXAMPLE}")
    return build(CutList, read_object(path), path.name).cuts


def to_text(cuts: Iterable[Cut]) -> str:
    """Return the content of the file with one part in each line, so that a person can compare and change them."""
    lines = ",\n".join(f"    {json.dumps(cut.to_dict(), ensure_ascii=False)}" for cut in cuts)
    return f'{{\n  "cuts": [\n{lines}\n  ]\n}}\n'


def save(project_dir: Path, cuts: Sequence[Cut]) -> Path | None:
    """Write a list with times in milliseconds and return the copy of the old one, when there was another."""
    rounded = [replace(cut, from_=round(cut.from_, TIME_DIGITS), to=round(cut.to, TIME_DIGITS)) for cut in cuts]
    return write_file(path_of(project_dir), to_text(CutList(tuple(rounded)).cuts).encode())


def _without(cut: Cut, start: float, end: float) -> list[Cut]:
    sides = (cut.from_, min(cut.to, start)), (max(cut.from_, end), cut.to)
    return [replace(cut, from_=first, to=last) for first, last in sides if last > first]


def take_out(cuts: Iterable[Cut], spans: Mapping[str, Sequence[tuple[float, float]]], shortest: float) -> list[Cut]:
    """Remove moments of recordings, named by ``file`` and in seconds, from every part that shows them.

    What is left of a part and lasts ``shortest`` seconds or less goes too, because nobody could follow it.
    """
    kept: list[Cut] = []
    for cut in cuts:
        rest = [cut]
        for start, end in spans.get(cut.file, ()):
            rest = [side for part in rest for side in _without(part, start, end)]
        kept += rest if rest == [cut] else [part for part in rest if part.to - part.from_ > shortest]
    return kept


def recording_of(project_dir: Path, file: str) -> Path | None:
    """Find a recording from the folder of the project, or else from the folder where reels runs."""
    name = safe_relative_path(file)
    return next((path for folder in (project_dir, Path()) if (path := folder / name).is_file()), None)


def _place_of(project_dir: Path, file: str) -> Path:
    """Return the path of a recording. A deleted one lies where a manifest still knows it, or where its folder is."""
    if found := recording_of(project_dir, file):
        return found
    name, folders = safe_relative_path(file), (project_dir, Path())
    known = (folder / name for folder in folders if find_record(Path.cwd(), folder / name))
    likely = (folder / name for folder in folders if (folder / name.parts[0]).is_dir())
    return next(chain(known, likely), project_dir / name)


def sources(clip: Path) -> list[Path]:
    """Return the recordings behind the clip of a cut list, or the file itself when it is another video.

    A deleted recording stays in the answer, because the clip still shows it and its license still counts.
    """
    project_dir = clip.parent.parent
    if clip != clip_of(project_dir) or not path_of(project_dir).is_file():
        return [clip]
    try:
        files = dict.fromkeys(cut.file for cut in load(project_dir))
    except ValueError:
        return [clip]
    return [_place_of(project_dir, file) for file in files]
