from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import batched, groupby

from reelskit.project.captions import Caption, Word, parse_srt, read_time

type Line = tuple[int, str]
type Parsed = tuple[list[Caption], list[str]]

_ARROW = "-->"
_LINE_END = re.compile(r"\r\n|\r|\n")
_VTT_HEADER = re.compile(r"WEBVTT(?:[ \t].*)?")
_VTT_NO_CAPTION = re.compile(rf"{_VTT_HEADER.pattern}|NOTE(?:[ \t].*)?|(?:STYLE|REGION)[ \t]*")
_VTT_TIME_TAG = re.compile(r"<(\d[^<>]*)>")
_VTT_OTHER_TAG = re.compile(r"<(?![\s\d])[^<>]*>")
_ASS_SECTION = re.compile(r"\[.+\]")
_ASS_EVENTS = "[events]"
_ASS_UNUSED_EVENTS = {"comment", "picture", "sound", "movie", "command"}
_ASS_TAGS = re.compile(r"\{([^}]*)\}")
_ASS_DRAWING = re.compile(r"\\p(\d+)")
_ASS_SPACES = {r"\N": "\n", r"\n": " ", r"\h": "\N{NO-BREAK SPACE}"}


@dataclass(frozen=True, slots=True)
class _Event:
    line: Line
    kind: str
    fields: list[str]
    values: str


def _problem(line: Line, reason: str) -> str:
    number, text = line
    return f"line {number}: {reason}: '{text.strip()[:40]}'"


def _collect[T](read: Callable[[T], Caption | None], parts: Iterable[T]) -> Parsed:
    """Read every part of a file and keep the problems of all of them."""
    captions: list[Caption] = []
    problems: list[str] = []
    for part in parts:
        try:
            if caption := read(part):
                captions.append(caption)
        except ValueError as error:
            problems.append(str(error))
    if not captions and not problems:
        problems.append("the file has no captions")
    return captions, problems


def _times(line: Line, first: str, last: str) -> tuple[float, float]:
    start, end = read_time(first), read_time(last)
    if start is None or end is None:
        raise ValueError(_problem(line, "cannot read the time"))
    return start, end


def _tidy(text: str) -> str:
    return "\n".join(line for line in map(str.strip, text.split("\n")) if line)


def _blocks(lines: list[str]) -> Iterator[list[Line]]:
    """Yield the numbered lines between empty lines. A line of spaces belongs to its block, as in the standard."""
    for filled, block in groupby(enumerate(lines, start=1), key=lambda line: line[1] != ""):
        if filled:
            yield list(block)


def _cue_text(line: Line, start: float, payload: str) -> tuple[str, tuple[Word, ...]]:
    """Return the text of a cue without tags, and its words when tags such as ``<00:00:01.500>`` give their times."""
    first, *timed = _VTT_TIME_TAG.split(_VTT_OTHER_TAG.sub("", payload))
    pieces = [(start, html.unescape(first))]
    for tag, piece in batched(timed, 2, strict=True):
        time = read_time(tag)
        if time is None:
            raise ValueError(_problem(line, f"cannot read the word time <{tag}> in the caption"))
        pieces.append((time, html.unescape(piece)))
    words = tuple(Word(word, time) for time, piece in pieces for word in piece.split())
    return _tidy("".join(piece for _, piece in pieces)), words if timed else ()


def _read_block(block: list[Line]) -> Caption | None:
    """Read one cue. The header, comments, styles and regions are no captions."""
    silent = _VTT_NO_CAPTION.fullmatch(block[0][1]) is not None
    arrows = [place for place, (_, text) in enumerate(block) if _ARROW in text]
    timed = not silent and arrows[:1] in ([0], [1])
    if misplaced := arrows[1:] if timed else arrows:
        raise ValueError(_problem(block[misplaced[0]], "an empty line is missing before this time"))
    if silent:
        return None
    if not timed:
        raise ValueError(_problem(block[0], "text without a time"))
    line, *payload = block[arrows[0] :]
    first, _, rest = line[1].partition(_ARROW)
    start, end = _times(line, first, "".join(rest.split()[:1]))
    text, words = _cue_text(line, start, "\n".join(text for _, text in payload))
    if not text:
        raise ValueError(_problem(line, "a caption without text"))
    return Caption(start, end, text, words)


def parse_vtt(text: str) -> Parsed:
    """Read the cues of a WebVTT file, https://www.w3.org/TR/webvtt1/, without styles and comments."""
    lines = _LINE_END.split(text)
    if not _VTT_HEADER.fullmatch(lines[0]):
        return [], [_problem((1, lines[0]), "a WebVTT file must start with WEBVTT")]
    return _collect(_read_block, _blocks(lines))


def _events(text: str) -> Iterator[_Event]:
    """Yield the lines of the events section, each with the fields that the last Format line names."""
    section = ""
    fields: list[str] = []
    for number, line in enumerate(_LINE_END.split(text), start=1):
        name, _, values = line.partition(":")
        kind = name.strip().lower()
        if _ASS_SECTION.fullmatch(line.strip()):
            section = line.strip().lower()
        elif section != _ASS_EVENTS or not line.strip() or line.startswith(";"):
            continue
        elif kind == "format":
            fields = [field.strip().lower() for field in values.split(",")]
        elif kind not in _ASS_UNUSED_EVENTS:
            yield _Event((number, line), kind, fields, values)


def _event_text(raw: str) -> tuple[str, bool]:
    """Return the text of an event without override tags, and whether the event draws a shape.

    Only the part up to the last ``}`` can hold tags. The rest is not searched, many open braces make that very slow.
    """
    closed = raw.rfind("}") + 1
    first, *tagged = _ASS_TAGS.split(raw[:closed])
    shown, drawing, draws = [first], False, False
    for tags, piece in batched(tagged, 2, strict=True):
        for scale in _ASS_DRAWING.findall(tags):
            drawing = int(scale) > 0
        draws |= drawing
        if not drawing:
            shown.append(piece)
    if not drawing:
        shown.append(raw[closed:])
    text = "".join(shown)
    for mark, space in _ASS_SPACES.items():
        text = text.replace(mark, space)
    return _tidy(text), draws


def _read_event(event: _Event) -> Caption | None:
    """Read one Dialogue line. A line that only draws a shape is no caption."""
    if event.kind != "dialogue":
        raise ValueError(_problem(event.line, "text without a time"))
    if event.fields[-1:] != ["text"] or not {"start", "end"} <= set(event.fields):
        reason = "the Format line above must name Start and End, and Text as the last field"
        raise ValueError(_problem(event.line, reason))
    values = event.values.split(",", len(event.fields) - 1)
    if len(values) != len(event.fields):
        raise ValueError(_problem(event.line, f"expected {len(event.fields)} values, as in the Format line"))
    named = dict(zip(event.fields, values, strict=True))
    start, end = _times(event.line, named["start"], named["end"])
    text, draws = _event_text(named["text"])
    if not text and not draws:
        raise ValueError(_problem(event.line, "a caption without text"))
    return Caption(start, end, text) if text else None


def parse_ass(text: str) -> Parsed:
    """Read the Dialogue lines of an ASS file by their start. The same line in several layers is one caption."""
    if _ASS_EVENTS not in text.lower():
        return [], ["the file has no [Events] section, so it is not an ASS file"]
    captions, problems = _collect(_read_event, _events(text))
    return list(dict.fromkeys(sorted(captions, key=lambda caption: caption.start))), problems


_READERS: dict[str, Callable[[str], Parsed]] = {".vtt": parse_vtt, ".ass": parse_ass, ".ssa": parse_ass}


def parse(text: str, suffix: str) -> Parsed:
    """Read a caption file by its suffix. A file with another suffix is read as SRT."""
    return _READERS.get(suffix.lower(), parse_srt)(text)
