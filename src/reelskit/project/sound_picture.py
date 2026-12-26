"""Draws the sound of a film with its scene changes, texts, beats and the places to check."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from reelskit.project.canvas import Canvas, Label, choose_font, text_width, wrap
from reelskit.project.captions import Caption
from reelskit.project.marks import Mark
from reelskit.project.timeline import Timeline
from reelskit.sound.levels import STEPS_PER_S, amplitude
from reelskit.sound.loudness import TRUE_PEAK_DB

WIDTH, LEFT, RIGHT = 1480, 92, 1448
MAX_ROW_S = 15
TITLE_SIZE, TEXT_SIZE = 22, 15
INK, GRAY, LIGHT, SHADE = "#1F2328", "#57606A", "#D0D7DE", "#F1F4F7"
AVERAGE, PEAK, ALERT, ALERT_LIGHT, WHITE = "#4B6A88", "#B3C3D3", "#B42318", "#FBE3DF", "#FFFFFF"
MARK_BAND, HIT_BAND, WAVE, BEAT_BAND, AXIS_BAND = 6, 12, 92, 12, 22
BADGE, LINE, ROW_GAP = 22, 18, 18
HIT = 9
MAX_BADGE_LEVELS = 3
SHORTEST_TEXT, TEXT_LINES = 120, 2
GAP = 8


@dataclass(frozen=True, slots=True)
class Row:
    """Part of the film drawn from left to right. ``scale`` is the number of pixels per second."""

    start: float
    end: float
    scale: float

    def x(self, second: float) -> int:
        return LEFT + round((min(max(second, self.start), self.end) - self.start) * self.scale)

    def shows(self, start: float, end: float) -> bool:
        return start < self.end and end > self.start

    def has_words_of(self, text: Caption) -> bool:
        """Tell whether the middle of a text is in this row. Its words are written only there."""
        return self.start <= (text.start + text.end) / 2 < self.end


def split_rows(duration: float) -> list[Row]:
    """Cut a film into rows of the same whole number of seconds, so that one second is wide enough to see a hit."""
    length = math.ceil(duration / math.ceil(duration / MAX_ROW_S))
    scale = (RIGHT - LEFT) / length
    return [Row(start, min(start + length, duration), scale) for start in range(0, math.ceil(duration), length)]


def stack(spans: Sequence[tuple[int, int]]) -> list[int]:
    """Give each span, sorted by its start, the first level where it does not touch an earlier one."""
    ends: list[int] = []
    levels: list[int] = []
    for start, end in spans:
        level = next((level for level, last in enumerate(ends) if last + GAP <= start), len(ends))
        ends[level:] = [end] if level == len(ends) else [end, *ends[level + 1 :]]
        levels.append(level)
    return levels


def _badge_texts(marks: Sequence[tuple[int, Mark]], row: Row) -> list[tuple[int, str, int]]:
    """Return the place, text and level of each badge. Many badges in one row show only their numbers."""
    badges: list[tuple[int, str, int]] = []
    for texts in ([f"{number} {mark.label}" for number, mark in marks], [str(number) for number, _ in marks]):
        widths = [text_width(text, TEXT_SIZE) + GAP for text in texts]
        places = [min(row.x(mark.start), RIGHT - width) for (_, mark), width in zip(marks, widths, strict=True)]
        levels = stack([(place, place + width) for place, width in zip(places, widths, strict=True)])
        badges = list(zip(places, texts, levels, strict=True))
        if max(levels, default=0) < MAX_BADGE_LEVELS:
            break
    return badges


def _badge(canvas: Canvas, x: int, y: int, text: str) -> int:
    width = text_width(text, TEXT_SIZE) + GAP
    canvas.rectangle(x, y, width, BADGE - 2, ALERT)
    canvas.labels.append(Label(x + width // 2, y + 15, text, TEXT_SIZE, WHITE, 0.5))
    return width


def _draw_badges(canvas: Canvas, row: Row, marks: Sequence[tuple[int, Mark]]) -> None:
    here = [(number, mark) for number, mark in marks if row.start <= mark.start < row.end]
    badges = _badge_texts(here, row)
    height = BADGE * (max((level for *_, level in badges), default=-1) + 1)
    bottom = canvas.add_space(height) + height
    for (_, mark), (_, _, level) in zip(here, badges, strict=True):
        canvas.rectangle(row.x(mark.start), bottom - BADGE * level, 2, BADGE * level, ALERT)
    for x, text, level in badges:
        _badge(canvas, x, bottom - BADGE * (level + 1), text)


def _draw_background(canvas: Canvas, row: Row, top: int, timeline: Timeline, marks: Sequence[tuple[int, Mark]]) -> None:
    """Shade every second scene and the places to check."""
    edges = [0, *(timeline.changes or ()), timeline.duration]
    height = MARK_BAND + HIT_BAND + WAVE
    for start, end in zip(edges[1::2], edges[2::2], strict=False):
        canvas.rectangle(row.x(start), top, row.x(end) - row.x(start), height, SHADE)
    for _, mark in marks:
        if row.shows(mark.start, mark.end):
            left, width = row.x(mark.start), max(row.x(mark.end) - row.x(mark.start), 3)
            canvas.rectangle(left, top, width, height, ALERT_LIGHT)
            canvas.rectangle(left, top, width, MARK_BAND, ALERT)


def _draw_wave(canvas: Canvas, row: Row, bottom: int, timeline: Timeline) -> None:
    """Draw one column per pixel. It also counts the step before, because one step is shorter than a wave of a bass."""
    levels, limit = timeline.levels, amplitude(TRUE_PEAK_DB)
    for x in range(LEFT, row.x(row.end)):
        step = int((row.start + (x - LEFT) / row.scale) * STEPS_PER_S)
        after = max(int((row.start + (x + 1 - LEFT) / row.scale) * STEPS_PER_S), step + 1)
        first = max(step - 1, 0)
        peak, average = (amplitude(max(values[first:after])) for values in (levels.peaks, levels.averages))
        for value, color in ((peak, ALERT if peak > limit else PEAK), (average, AVERAGE)):
            height = round(min(value, 1) * WAVE)
            canvas.rectangle(x, bottom - height, 1, height, color)
    canvas.dashes(LEFT, bottom - round(limit * WAVE), row.x(row.end) - LEFT, GRAY)
    canvas.rectangle(LEFT, bottom, row.x(row.end) - LEFT, 1, GRAY)


def _draw_sound(canvas: Canvas, row: Row, timeline: Timeline, marks: Sequence[tuple[int, Mark]]) -> None:
    top = canvas.add_space(MARK_BAND + HIT_BAND + WAVE + BEAT_BAND)
    bottom = top + MARK_BAND + HIT_BAND + WAVE
    _draw_background(canvas, row, top, timeline, marks)
    _draw_wave(canvas, row, bottom, timeline)
    for change in timeline.changes or ():
        if row.start <= change < row.end:
            canvas.rectangle(row.x(change) - 1, top, 2, bottom - top, INK)
    for hit in timeline.hits:
        if row.start <= hit.time < row.end:
            canvas.triangle(row.x(hit.time), top + MARK_BAND + 1, HIT, INK)
    for times, width, height in ((timeline.beats.beats, 3, 4), (timeline.beats.bars, 5, 9)):
        for time in times:
            if row.start <= time < row.end:
                canvas.rectangle(row.x(time) - width // 2, bottom + 1, width, height, INK)
    canvas.labels.append(Label(LEFT - 12, bottom - WAVE // 2 + 5, "sound", TEXT_SIZE, GRAY, 1))


def _draw_axis(canvas: Canvas, row: Row) -> None:
    top = canvas.add_space(AXIS_BAND)
    for second in range(math.ceil(row.start), math.floor(row.end) + 1):
        canvas.rectangle(row.x(second), top - 4, 1, 4, GRAY)
        canvas.labels.append(Label(row.x(second), top + 13, f"{second // 60}:{second % 60:02}", TEXT_SIZE, GRAY, 0.5))


def _draw_texts(canvas: Canvas, row: Row, name: str, texts: Sequence[Caption]) -> None:
    """Draw a bar for the exact time of each text and its words under the bar."""
    here = [text for text in sorted(texts, key=lambda text: text.start) if row.shows(text.start, text.end)]
    spans, blocks = [], []
    for text in here:
        left, right = row.x(text.start), row.x(text.end)
        words = text.text if row.has_words_of(text) else ""
        lines = wrap(words, max(right - left - 4, SHORTEST_TEXT), TEXT_SIZE, TEXT_LINES)
        width = max((text_width(line, TEXT_SIZE) for line in lines), default=0)
        blocks.append((min(left, RIGHT - width), lines))
        spans.append((min(left, RIGHT - width), max(right - GAP, left + width)))
    levels = stack(spans)
    height = 8 + LINE * max((len(lines) for _, lines in blocks), default=0)
    top = canvas.add_space(height * (max(levels, default=-1) + 1))
    for text, (x, lines), level in zip(here, blocks, levels, strict=True):
        y = top + height * level
        canvas.rectangle(row.x(text.start), y, max(row.x(text.end) - row.x(text.start) - 2, 2), 4, GRAY)
        for index, line in enumerate(lines, start=1):
            canvas.labels.append(Label(x, y + 2 + LINE * index, line, TEXT_SIZE, INK))
    if here:
        canvas.labels.append(Label(LEFT - 12, top + 2 + LINE, name, TEXT_SIZE, GRAY, 1))


def _legend(timeline: Timeline, marks: Sequence[Mark]) -> list[tuple[str, str]]:
    entries = [
        ("peak", "peak", True),
        ("average", "average level", True),
        ("limit", f"peak limit {TRUE_PEAK_DB:g} dBTP", True),
        ("change", "scene change", bool(timeline.changes)),
        ("hit", "hit in the sound", bool(timeline.hits)),
        ("beat", "beat", bool(timeline.beats.beats)),
        ("bar", "first beat of a bar", bool(timeline.beats.bars)),
        ("mark", "place to check, see the list", bool(marks)),
    ]
    return [(sign, text) for sign, text, present in entries if present]


def _draw_sign(canvas: Canvas, sign: str, x: int, y: int) -> None:
    """Draw the sign of a legend entry in a box of 20 by 14 pixels."""
    match sign:
        case "peak" | "average":
            canvas.rectangle(x, y, 20, 14, PEAK if sign == "peak" else AVERAGE)
        case "limit":
            canvas.dashes(x, y + 7, 20, GRAY)
        case "change":
            canvas.rectangle(x + 9, y - 2, 2, 18, INK)
        case "hit":
            canvas.triangle(x + 10, y + 3, HIT, INK)
        case "beat":
            canvas.rectangle(x + 9, y + 5, 3, 4, INK)
        case "bar":
            canvas.rectangle(x + 8, y + 3, 5, 9, INK)
        case _:
            _badge(canvas, x, y - 3, "1")


def _draw_header(canvas: Canvas, timeline: Timeline, marks: Sequence[Mark]) -> None:
    top = canvas.add_space(92)
    changes = "" if timeline.changes is None else f"{len(timeline.changes)}, "
    source = f"Sound: {timeline.sound_source}.   Scene changes: {changes}{timeline.change_source}."
    canvas.labels.append(Label(LEFT, top + 28, f"{timeline.name}, {timeline.duration:g} s", TITLE_SIZE, INK))
    canvas.labels.append(Label(LEFT, top + 50, source, TEXT_SIZE, GRAY))
    x = LEFT
    for sign, text in _legend(timeline, marks):
        _draw_sign(canvas, sign, x, top + 62)
        canvas.labels.append(Label(x + 28, top + 74, text, TEXT_SIZE, INK))
        x += 28 + text_width(text, TEXT_SIZE) + 20


def draw(timeline: Timeline, marks: Sequence[Mark]) -> Canvas:
    canvas, numbered = Canvas(WIDTH), list(enumerate(marks, start=1))
    _draw_header(canvas, timeline, marks)
    for row in split_rows(timeline.duration):
        _draw_badges(canvas, row, numbered)
        _draw_sound(canvas, row, timeline, numbered)
        _draw_axis(canvas, row)
        for name, texts in timeline.texts.items():
            _draw_texts(canvas, row, name, texts)
        canvas.add_space(ROW_GAP)
    return canvas


def save_picture(timeline: Timeline, marks: Sequence[Mark], out: Path) -> Path:
    canvas = draw(timeline, marks)
    return canvas.save(out, choose_font(label.text for label in canvas.labels))
