"""Moves the captions of recordings to the times of a clip that is cut from them.

The captions of a recording lie next to it with its own times, so they fit every new version of the cut list.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from reelskit.project import caption_formats
from reelskit.project.caption_edit import Values, read
from reelskit.project.captions import Caption, decode, text_problems, timing_problems, to_values
from reelskit.schema import SpecError, build
from reelskit.standards import MIN_CAPTION_PART_S

ENDINGS = (".captions.json", ".srt", ".vtt", ".ass", ".ssa")
WORD_HEARD_S = 0.05
SAME_MOMENT_S = 0.002


@dataclass(frozen=True, slots=True)
class Span:
    """A part of a recording in the clip: its second ``start`` plays at ``first``, and at ``last`` the part ends."""

    file: str
    start: float
    speed: float
    first: float
    last: float

    @property
    def end(self) -> float:
        return self.start + (self.last - self.first) * self.speed

    def moved(self, second: float) -> float:
        """Return the time in the clip in whole milliseconds, never later than the end of this part."""
        moment = min(max(self.first + (second - self.start) / self.speed, self.first), self.last)
        return math.floor(moment * 1000 + 1e-6) / 1000

    def holds(self, caption: Values) -> bool:
        return bool(caption["start"] >= self.start - SAME_MOMENT_S and caption["end"] <= self.end + SAME_MOMENT_S)


@dataclass(slots=True)
class _Part:
    """What one or more touching parts of the clip show of one caption. ``words`` are the numbers of its words."""

    file: str
    number: int
    values: Values
    start: float
    end: float
    source_end: float
    is_whole: bool
    words: list[tuple[int, Values]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Moved:
    """The captions of the clip.

    ``unsure`` holds for every recording the numbers of captions without word times that lost a part of their time.
    """

    captions: list[Values]
    unsure: dict[str, list[int]]


def file_of(recording: Path) -> Path | None:
    """Return the captions next to a recording: ``talk.captions.json`` or ``talk.srt`` for ``talk.mp4``."""
    names = (recording.with_name(f"{recording.stem}{ending}") for ending in ENDINGS)
    return next((path for path in names if path.is_file()), None)


def load(path: Path) -> list[Values]:
    """Read the captions of a recording with every field, and refuse times or words that do not fit."""
    if path.suffix.lower() == ".json":
        items: list[Values] = read(path)["captions"]
        problems: list[str] = []
    else:
        parsed, problems = caption_formats.parse(decode(path.read_bytes())[0], path.suffix)
        items = list(map(to_values, parsed))
        for item in items:
            item.setdefault("words", [])
    if not problems:
        captions = [_caption(item) for item in items]
        problems = text_problems(captions) + timing_problems(captions, None)
    if problems:
        raise SpecError([f"{path.name}: {problem}" for problem in problems])
    return items


def _caption(item: Values) -> Caption:
    words = [{name: word[name] for name in ("text", "start", "end") if name in word} for word in item.get("words", ())]
    known = {name: item[name] for name in ("start", "end", "text")} | {"words": words}
    return build(Caption, known, "caption")


def _heard(caption: Values, span: Span) -> list[tuple[int, Values]]:
    """Return the words that start in the part of the recording, with their times in the clip."""
    words = []
    for number, word in enumerate(caption["words"]):
        if span.start <= word["start"] + WORD_HEARD_S < span.end:
            times = {name: span.moved(word[name]) for name in ("start", "end") if name in word}
            words.append((number, word | times))
    return words


def _parts(captions: Sequence[Values], span: Span) -> Iterator[_Part]:
    for number, caption in enumerate(captions, start=1):
        if caption["start"] >= span.end or caption["end"] <= span.start:
            continue
        words = _heard(caption, span) if caption.get("words") else []
        if words or not caption.get("words"):
            times = span.moved(caption["start"]), span.moved(caption["end"])
            yield _Part(span.file, number, caption, *times, span.end, span.holds(caption), words)


def _continues(earlier: _Part, later: _Part, span: Span) -> bool:
    """Tell if a caption goes on after a cut that took out something from the middle of it."""
    same = (earlier.file, earlier.number) == (later.file, later.number)
    touches = later.start - earlier.end <= SAME_MOMENT_S
    return same and touches and span.start >= earlier.source_end - SAME_MOMENT_S


def _joined(spans: Iterable[Span], captions: dict[str, list[Values]]) -> list[_Part]:
    parts: list[_Part] = []
    for span in spans:
        for part in _parts(captions.get(span.file, ()), span):
            if parts and _continues(parts[-1], part, span):
                last = parts[-1]
                last.end, last.source_end = part.end, part.source_end
                last.words += part.words
            else:
                parts.append(part)
    return parts


def _text(caption: Values, words: list[tuple[int, Values]]) -> str:
    """Build the text from the words that stay, each with the space or line break that stood before it."""
    text: str = caption["text"]
    before: list[str] = []
    place = 0
    for word in caption["words"]:
        found = text.index(word["text"], place)
        before.append(text[place:found])
        place = found + len(word["text"])
    if len(words) == len(before):
        return text
    return "".join(f"{before[number]}{word['text']}" for number, word in words).strip()


def _values(part: _Part) -> Values:
    values = part.values | {"start": part.start, "end": part.end}
    if part.words:
        values |= {"text": _text(part.values, part.words), "words": [word for _, word in part.words]}
    elif not values.get("words", True):
        del values["words"]
    return values


def move(spans: Iterable[Span], captions: dict[str, list[Values]]) -> Moved:
    """Give the captions of every recording their times in the clip.

    Words decide what stays of a caption that is cut. Without word times its whole text stays, unless too little of
    its time is left to read anything.
    """
    parts = [part for part in _joined(spans, captions) if part.is_whole or part.end - part.start >= MIN_CAPTION_PART_S]
    unsure: dict[str, set[int]] = {}
    for part in parts:
        if not part.is_whole and not part.words:
            unsure.setdefault(part.file, set()).add(part.number)
    captions_of_clip = [_values(part) for part in parts if part.end > part.start]
    return Moved(captions_of_clip, {file: sorted(numbers) for file, numbers in unsure.items()})


def to_text(captions: list[Values]) -> str:
    return json.dumps({"captions": captions}, ensure_ascii=False, indent=2) + "\n"
