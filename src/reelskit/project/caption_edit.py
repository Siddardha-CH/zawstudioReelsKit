from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from reelskit.delivery.output import replacing
from reelskit.project.captions import (
    FILE_NAME,
    STREAM_GAP_S,
    Caption,
    CaptionFile,
    Word,
    clock,
    reading_speed,
    text_problems,
    timing_problems,
)
from reelskit.schema import SCHEMA_FIELD, SpecError, build, read_object
from reelskit.standards import CAPTION_LINE_LENGTH, MAX_CAPTION_LINES

TIME_DIGITS = 3
PREVIEW_LENGTH = 40
_OWN_FIELDS = {"start", "end", "text", "words"}
_TURNS = ("-", "\N{EN DASH}", "\N{EM DASH}", ">>")
_BACKUP = re.compile(r"captions\.backup-(\d+)\.json", re.IGNORECASE)

type Values = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Edit:
    """What to do with the captions: scale the times from ``origin`` on, add ``shift``, then join the short ones."""

    shift: float = 0.0
    scale: float = 1.0
    origin: float | None = None
    shortest: float | None = None

    @property
    def moves(self) -> bool:
        return self.shift != 0 or self.scale != 1

    def moved(self, second: float) -> float:
        """Scale around the origin, or around zero without one. Rounding to milliseconds keeps touching times equal."""
        origin = self.origin or 0.0
        return round(origin + (second - origin) * self.scale + self.shift, TIME_DIGITS)


@dataclass(frozen=True, slots=True)
class Part:
    """One caption of the result and the numbers of the old captions in it. ``values`` keeps every field."""

    first: int
    last: int
    values: Values

    @property
    def numbers(self) -> str:
        return f"{self.first}" if self.first == self.last else f"{self.first} to {self.last}"

    @property
    def name(self) -> str:
        return f"{'caption' if self.first == self.last else 'captions'} {self.numbers}"

    @property
    def length(self) -> float:
        length: float = self.values["end"] - self.values["start"]
        return round(length, TIME_DIGITS)


@dataclass(frozen=True, slots=True)
class Result:
    parts: list[Part]
    captions: list[Caption]
    problems: list[str]
    notes: list[str]


def _known(kind: type, values: Values) -> Values:
    names = {field.name for field in fields(kind)}
    return {name: value for name, value in values.items() if name in names}


def _known_caption(item: Any) -> Any:
    if not isinstance(item, dict):
        return item
    known = _known(Caption, item)
    if isinstance(words := known.get("words"), list):
        known["words"] = [_known(Word, word) if isinstance(word, dict) else word for word in words]
    return known


def _captions(items: list[Any]) -> list[Caption]:
    """Read captions with the rules of the kit, but without the fields that this version does not know."""
    known = [_known_caption(item) for item in items]
    return list(build(CaptionFile, {"captions": known}, FILE_NAME).captions)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _has_times(words: object) -> bool:
    return isinstance(words, list) and all(
        isinstance(word, dict) and _is_number(word.get("start")) and _is_number(word.get("end", 0)) for word in words
    )


def read(path: Path) -> Values:
    """Read the whole file, also fields that this version does not know, and refuse one that cannot be edited."""
    document = read_object(path)
    if not isinstance(document.get("captions"), list):
        raise SpecError([f"{path.name}: captions must be a list"])
    _captions(document["captions"])
    problems = [
        f"{path.name}: captions item {number}: words must be a list of objects with a start in seconds"
        for number, item in enumerate(document["captions"], start=1)
        if not _has_times(item.get("words", []))
    ]
    if problems:
        raise SpecError(problems)
    return document


def unknown_fields(document: Values) -> list[str]:
    found = set(document) - set(_known(CaptionFile, document)) - {SCHEMA_FIELD}
    for item in document["captions"]:
        found |= set(item) - set(_known(Caption, item))
        for word in item.get("words", []):
            found |= {f"words.{name}" for name in set(word) - set(_known(Word, word))}
    return sorted(found)


def _retimed(values: Values, edit: Edit) -> Values:
    """Move the times of a caption or a word. One that lasts at the origin keeps its start and gets a new end."""
    changed = dict(values)
    origin = -math.inf if edit.origin is None else edit.origin
    if values["start"] >= origin:
        changed["start"] = edit.moved(values["start"])
    if "end" in values and values["end"] > origin:
        changed["end"] = edit.moved(values["end"])
    if "words" in values:
        changed["words"] = [_retimed(word, edit) for word in values["words"]]
    return changed


def _joined_text(earlier: str, later: str) -> str | None:
    """Join two texts with a space, or with a line break when the line gets too long."""
    for space in (" ", "\n"):
        text = f"{earlier.rstrip()}{space}{later.lstrip()}"
        lines = text.splitlines()
        if len(lines) <= MAX_CAPTION_LINES and max(map(len, lines)) <= CAPTION_LINE_LENGTH:
            return text
    return None


def _starts_turn(text: str) -> bool:
    """Tell if a text starts with a sign of a new speaker: a hyphen, ``>>`` or a name such as ``ANNA:``."""
    name, colon, _ = text.partition(":")
    return text.lstrip().startswith(_TURNS) or (colon != "" and name.isupper())


def _separate_fields(earlier: Values, later: Values) -> list[str]:
    """List fields that one caption cannot hold for both. A list or an object may point at words, so it never fits."""
    names = sorted((earlier.keys() | later.keys()) - _OWN_FIELDS)
    return [
        name
        for name in names
        if name not in earlier or earlier[name] != later.get(name) or isinstance(earlier[name], (list, dict))
    ]


def _obstacle(earlier: Values, later: Values) -> str:
    """Say why two captions cannot be one. An empty text means that they can."""
    pause = round(later["start"] - earlier["end"], TIME_DIGITS)
    if pause > STREAM_GAP_S:
        return f"a pause of {pause:g} s is between them"
    if separate := _separate_fields(earlier, later):
        return f"one caption cannot hold the {separate[0]} of both"
    if _starts_turn(later["text"]):
        return "a new speaker starts there"
    if bool(earlier.get("words")) != bool(later.get("words")):
        return "only one of them has word times"
    if _joined_text(earlier["text"], later["text"]) is None:
        return f"the text does not fit in {MAX_CAPTION_LINES} lines of {CAPTION_LINE_LENGTH} characters"
    return ""


def _join(earlier: Part, later: Part) -> Part:
    first, second = earlier.values, later.values
    values = first | {"end": second["end"], "text": _joined_text(first["text"], second["text"])}
    if "words" in first:
        values["words"] = [*first["words"], *second.get("words", [])]
    return Part(earlier.first, later.last, values)


def _too_fast(part: Part, speed: int) -> str:
    length = len(part.values["text"])
    if length <= speed * part.length:
        return ""
    return f"together {length} characters in {part.length:.1f} s, readers need {length / speed:.1f} s"


def _refusal(earlier: Part, later: Part, speed: int) -> str:
    reason = _obstacle(earlier.values, later.values) or _too_fast(_join(earlier, later), speed)
    return f"with {earlier.name} ({reason})" if reason else ""


def _grown(short: Part, following: Iterable[Part], shortest: float, speed: int) -> tuple[Part, str]:
    """Join a short caption with the following ones until it is long enough and slow enough to read.

    Return the best caption that was found and why it did not grow further.
    """
    best = group = short
    refusal = ""
    for part in following:
        if obstacle := _obstacle(group.values, part.values):
            return best, refusal or f"with {part.name} ({obstacle})"
        group = _join(group, part)
        if fast := _too_fast(group, speed):
            refusal = refusal or f"with {part.name} ({fast})"
            continue
        best, refusal = group, ""
        if best.length >= shortest:
            break
    return best, refusal


def _still_short(part: Part, *refusals: str) -> str:
    reasons = " or ".join(filter(None, refusals))
    return f"{part.name}: still {part.length:g} s long, {f'not joined {reasons}' if reasons else 'the only caption'}"


def _merged(parts: list[Part], shortest: float, speed: int) -> tuple[list[Part], list[str]]:
    """Join captions shorter than ``shortest`` with the following ones, or else with the one before."""
    result: list[Part] = []
    notes: list[str] = []
    done = 0
    while done < len(parts):
        part, after, before = parts[done], "", ""
        if part.length < shortest:
            part, after = _grown(part, parts[done + 1 :], shortest, speed)
        done = part.last
        if part.length < shortest and result:
            before = _refusal(result[-1], part, speed)
            part = part if before else _join(result.pop(), part)
        if part.length < shortest:
            notes.append(_still_short(part, after, before))
        result.append(part)
    return result, notes


def _checked(parts: list[Part], notes: list[str], duration: float | None) -> Result:
    captions = _captions([part.values for part in parts])
    return Result(parts, captions, text_problems(captions) + timing_problems(captions, duration), notes)


def apply(document: Values, edit: Edit, duration: float | None) -> Result:
    """Edit the captions and check them. Broken times are reported before a merge, with the numbers of the file."""
    items = document["captions"]
    parts = [Part(n, n, _retimed(item, edit) if edit.moves else item) for n, item in enumerate(items, start=1)]
    result = _checked(parts, [], duration)
    if edit.shortest is None or result.problems:
        return result
    return _checked(*_merged(parts, edit.shortest, reading_speed(result.captions)), duration)


def _preview(part: Part) -> str:
    """Shorten a long text. A joined one stays whole, because two speakers could meet at its end."""
    words = " ".join(part.values["text"].split())
    if part.first != part.last or len(words) <= PREVIEW_LENGTH:
        return words
    return f"{words[: PREVIEW_LENGTH - 3].rstrip()}..."


def changes(document: Values, parts: list[Part]) -> list[tuple[str, str, str, str]]:
    """Return the number, the old time, the new time and the text of every caption that is not as before."""
    items = document["captions"]
    rows = []
    for part in parts:
        first, last, new = items[part.first - 1], items[part.last - 1], part.values
        if new != first:
            old_time = f"{clock(first['start'])} to {clock(last['end'])}"
            new_time = f"{clock(new['start'])} to {clock(new['end'])}"
            rows.append((part.numbers, old_time, new_time, _preview(part)))
    return rows


def _back_up(path: Path) -> Path:
    """Copy the file under the next number. An older backup is never overwritten."""
    found = filter(None, (_BACKUP.fullmatch(file.name) for file in path.parent.iterdir()))
    number = max((int(match[1]) for match in found), default=0) + 1
    backup = path.with_name(f"captions.backup-{number}.json")
    with backup.open("xb") as file:
        file.write(path.read_bytes())
    return backup


def save(path: Path, document: Values, parts: list[Part]) -> Path:
    """Replace the captions in one step and return the copy of the old file."""
    content = json.dumps(document | {"captions": [part.values for part in parts]}, ensure_ascii=False, indent=2)
    encoded = f"{content}\n".encode()
    try:
        with replacing(path) as unfinished:
            unfinished.write_bytes(encoded)
            backup = _back_up(path)
    except PermissionError as error:
        advice = "close the program that has it open or remove its write protection"
        raise PermissionError(f"cannot save {path}: {advice}") from error
    return backup
