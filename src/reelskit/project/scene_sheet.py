"""Draws contact sheets: one picture for every scene of the recordings, with its number, its time and its grade."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched
from pathlib import Path

from reelskit import progress
from reelskit.delivery.recording import Recording, picture_colors
from reelskit.delivery.runner import run_ffmpeg
from reelskit.delivery.scene_grades import FAIR, GOOD, NOT_GRADED, POOR, GradedScene
from reelskit.delivery.scenes import Scene
from reelskit.delivery.video_input import video_input
from reelskit.project.canvas import Canvas, Label, choose_font, text_width, wrap
from reelskit.project.captions import clock

LONGEST_SIDE = 400
SMALLEST_CELL, LEAST_COLUMNS = 200, 3
SHEET_WIDTH, SHEET_HEIGHT = 2100, 2000
GAP, HEADER = 16, 72
TITLE_SIZE, TEXT_SIZE, LINE = 22, 16, 22
GRADE_LINES = 2
INK, GRAY, SHADE, WHITE = "#1F2328", "#57606A", "#D0D7DE", "#FFFFFF"
GRADE_COLORS = {GOOD: "#1A7F37", FAIR: "#9A6700", POOR: "#CF222E", NOT_GRADED: GRAY}
HINT = "From the best to the worst picture and sound. The content needs your eyes."
NAME, WORKERS = "sheet", 4
ROUNDED_S = 0.001
NUMBER_HEIGHT = LINE + 4

type Size = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Layout:
    """Places of the pictures on a sheet. Every scene has a cell of the same size with its texts under the picture."""

    width: int
    height: int
    columns: int
    rows: int

    def place(self, index: int) -> Size:
        row, column = divmod(index, self.columns)
        return GAP + column * (self.width + GAP), HEADER + row * self.height


def shown_size(size: Size) -> Size:
    """Fit a picture into a square, so that upright and wide recordings can stand next to each other.

    A very flat one is stretched to the height of its number, which would cover the time below it.
    """
    share = LONGEST_SIDE / max(size)
    return max(1, round(size[0] * share)), max(NUMBER_HEIGHT, round(size[1] * share))


def layout(recordings: Collection[Recording], scenes: int) -> Layout:
    """Fill a sheet that people and models can still see in full. More scenes than its cells need another sheet."""
    widths, heights = zip(*(shown_size(recording.size) for recording in recordings), strict=True)
    width = max(SMALLEST_CELL, *widths)
    height = max(heights) + LINE * (GRADE_LINES + (1 if len(recordings) == 1 else 2)) + GAP
    columns = min((SHEET_WIDTH - GAP) // (width + GAP), max(scenes, LEAST_COLUMNS))
    return Layout(width, height, columns, (SHEET_HEIGHT - HEADER) // height)


def _picture_at(recording: Recording, second: float) -> bytes:
    """Return the first picture from a moment on, or nothing where the file has none or is damaged."""
    width, height = shown_size(recording.size)
    filters = ",".join([*picture_colors(recording), f"scale={width}:{height}", "format=gbrp"])
    source = ("-ss", f"{second:.3f}", *video_input(recording.file), "-map", "0:V:0", "-frames:v", "1")
    try:
        pixels = run_ffmpeg(*source, "-vf", filters, "-f", "rawvideo", "-")
    except RuntimeError:
        return b""
    return pixels if len(pixels) == width * height * 3 else b""


def _picture(recording: Recording, scene: Scene) -> bytes:
    """Return the middle picture. A screen recording can hold one picture for the whole scene, which is at its start."""
    middle = _picture_at(recording, (scene.start + scene.end) / 2)
    progress.advance()
    return middle or _picture_at(recording, max(scene.start - ROUNDED_S, 0))


def _end_of(name: str, width: int) -> str:
    """Shorten a long path at its start, because recordings of one camera differ only at the end of their names."""
    if text_width(name, TEXT_SIZE) <= width:
        return name
    while text_width(f"…{name}", TEXT_SIZE) > width:
        name = name[1:]
    return f"…{name}"


def _draw_picture(canvas: Canvas, place: Size, size: Size, pixels: bytes, number: str) -> None:
    (x, y), (width, height) = place, size
    if pixels:
        canvas.picture(x, y, width, pixels)
    else:
        canvas.rectangle(x, y, width, height, SHADE)
        canvas.labels.append(Label(x + width // 2, y + height // 2, "no picture", TEXT_SIZE, GRAY, 0.5))
    badge = text_width(number, TEXT_SIZE) + GAP
    canvas.rectangle(x, y, badge, NUMBER_HEIGHT, INK)
    canvas.labels.append(Label(x + badge // 2, y + 18, number, TEXT_SIZE, WHITE, 0.5))


def _texts(graded: GradedScene, several: bool, width: int) -> list[tuple[str, str]]:
    """Return the lines under a picture with their colors."""
    scene = graded.scene
    names = [(_end_of(scene.file, width), GRAY)] if several else []
    grade = wrap(graded.summary, width, TEXT_SIZE, GRADE_LINES)
    color = GRADE_COLORS[graded.grade]
    return [(f"{clock(scene.start)} to {clock(scene.end)}", INK), *names, *((line, color) for line in grade)]


def _draw(scenes: Sequence[GradedScene], recordings: Mapping[str, Recording], cells: Layout, title: str) -> Canvas:
    canvas = Canvas(cells.place(cells.columns - 1)[0] + cells.width + GAP)
    canvas.add_space(HEADER + math.ceil(len(scenes) / cells.columns) * cells.height)
    for text, letters, color, baseline in ((title, TITLE_SIZE, INK, 32), (HINT, TEXT_SIZE, GRAY, 56)):
        canvas.labels.append(Label(GAP, baseline, wrap(text, canvas.width - 2 * GAP, letters, 1)[0], letters, color))
    with ThreadPoolExecutor(WORKERS) as pool:
        pictures = list(pool.map(lambda graded: _picture(recordings[graded.scene.file], graded.scene), scenes))
    for index, (graded, pixels) in enumerate(zip(scenes, pictures, strict=True)):
        x, y = cells.place(index)
        size = shown_size(recordings[graded.scene.file].size)
        _draw_picture(canvas, (x, y), size, pixels, str(graded.scene.number))
        for line, (text, color) in enumerate(_texts(graded, len(recordings) > 1, cells.width), start=1):
            canvas.labels.append(Label(x, y + size[1] + LINE * line, text, TEXT_SIZE, color))
    return canvas


def _old_sheets(folder: Path) -> set[Path]:
    return {file for file in folder.glob(f"{NAME}-*.png") if file.stem.removeprefix(f"{NAME}-").isdecimal()}


def save_sheets(
    scenes: Sequence[GradedScene], recordings: Mapping[str, Recording], folder: Path, title: str
) -> dict[Path, tuple[GradedScene, ...]]:
    """Write ``sheet-01.png`` and so on. Sheets of an earlier run with more scenes would be wrong, so they go."""
    cells = layout(recordings.values(), len(scenes))
    pages = list(batched(scenes, cells.columns * cells.rows, strict=False))
    sheets = {folder / f"{NAME}-{number:02}.png": page for number, page in enumerate(pages, start=1)}
    progress.start("contact sheets", len(scenes))
    for number, (file, page) in enumerate(sheets.items(), start=1):
        count = f", sheet {number} of {len(pages)}" if len(pages) > 1 else ""
        canvas = _draw(page, recordings, cells, f"{title}{count}")
        canvas.save(file, choose_font(label.text for label in canvas.labels))
    for old in _old_sheets(folder) - set(sheets):
        old.unlink()
    return sheets
