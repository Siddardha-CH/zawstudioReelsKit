"""Position of the texts in a text film. The drawing and the checks use the same numbers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import Any

from reelskit.delivery.profiles import RATIOS, VERTICAL, Platform, Ratio
from reelskit.film.font import Font
from reelskit.standards import (
    DEFAULT_FADE_S,
    DEFAULT_LINE_HEIGHT,
    KERNING_RESERVE,
    LAYOUT_SIZE,
    MAX_LINE_HEIGHT,
    MIN_LINE_HEIGHT,
    SAFE_MARGIN,
)

CHAR_WIDTH_RATIO = 0.56
BOX_PADDING_Y = 0.15
DEFAULT_Y = 860
ALIGNMENTS = ("left", "center", "right")
PLACES = {"top": 0.0, "middle": 0.5, "lower-third": 1.0}


@dataclass(frozen=True, slots=True)
class Area:
    """Part of the frame that the letters of one line fill."""

    left: float
    top: int
    width: float
    height: int

    def meets(self, other: Area) -> bool:
        beside = self.left + self.width <= other.left or other.left + other.width <= self.left
        apart = self.top + self.height <= other.top or other.top + other.height <= self.top
        return not beside and not apart


@dataclass(frozen=True, slots=True, kw_only=True)
class Position:
    """Values that a text has only in one ratio. An empty one keeps the value of the text."""

    size: int | None = None
    y: int | None = None
    place: str | None = None
    align: str | None = None
    line_height: float | None = None


def own_values(position: Any) -> dict[str, Any]:
    """Return the values that a position sets. A new ``y`` also replaces the place of a text, and the other way."""
    names = [item.name for item in fields(position)]
    values = {name: value for name in names if (value := getattr(position, name)) is not None}
    for name, other in (("y", "place"), ("place", "y")):
        if name in values and other in names:
            values.setdefault(other, None)
    return values


def require_known(ratios: Mapping[str, object]) -> None:
    if unknown := [name for name in ratios if name not in RATIOS]:
        raise ValueError(f"unknown ratio '{unknown[0]}' in ratios, use one of: {', '.join(RATIOS)}")


@dataclass(frozen=True, slots=True, kw_only=True)
class TextBlock:
    """One of the ``texts`` of a scene. A scene has the same fields for its own text."""

    text: str
    start: float | None = None
    size: int = 96
    color: str = "#FFFFFF"
    y: int | None = None
    place: str | None = None
    align: str = "center"
    line_height: float = DEFAULT_LINE_HEIGHT
    fade_s: float = DEFAULT_FADE_S
    font: str | None = None
    ratios: Mapping[str, Position] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("text cannot be empty")
        self.check_layout()
        self.check_ratios()

    def check_ratios(self) -> None:
        """Try the position of every ratio, so that a wrong one is found in each check."""
        require_known(self.ratios)
        for name, position in self.ratios.items():
            try:
                replace(self, ratios={}, **own_values(position))
            except ValueError as error:
                raise ValueError(f"ratios {name}: {error}") from None

    def check_layout(self) -> None:
        """Refuse a wrong position of the text, also in a scene that shows only a clip."""
        if self.align not in ALIGNMENTS:
            raise ValueError(f"unknown align '{self.align}', use one of: {', '.join(ALIGNMENTS)}")
        if self.place is not None and self.place not in PLACES:
            raise ValueError(f"unknown place '{self.place}', use one of: {', '.join(PLACES)}")
        if self.place is not None and self.y is not None:
            raise ValueError("place and y both set the height of the text, use only one of them")
        if not MIN_LINE_HEIGHT <= self.line_height <= MAX_LINE_HEIGHT:
            limits = f"from {MIN_LINE_HEIGHT:g} to {MAX_LINE_HEIGHT:g}"
            raise ValueError(f"line_height is {self.line_height:g}, it must be {limits}")

    @property
    def lines(self) -> list[str]:
        return self.text.splitlines()

    @property
    def top(self) -> int:
        return DEFAULT_Y if self.y is None else self.y

    @property
    def line_tops(self) -> list[int]:
        return [self.top + round(index * self.size * self.line_height) for index in range(len(self.lines))]

    @property
    def height(self) -> int:
        """Return the height of all lines. The last one always counts 1.2 of the size, room for its lowest letters."""
        return round((len(self.lines) - 1) * self.size * self.line_height + self.size * DEFAULT_LINE_HEIGHT)

    def left(self, width: float, frame_width: int = LAYOUT_SIZE[0]) -> float:
        """Return the left edge of a line in the layout, from its width."""
        spare = frame_width - width
        return {"left": SAFE_MARGIN, "center": spare / 2, "right": spare - SAFE_MARGIN}[self.align]

    def drawn_left(self, frame: tuple[int, int]) -> str:
        """Return the same edge for ffmpeg, which measures the line itself in a frame of any size."""
        margin = round(SAFE_MARGIN * min(frame) / min(LAYOUT_SIZE))
        return {"left": str(margin), "center": "(w-text_w)/2", "right": f"w-text_w-{margin}"}[self.align]

    def areas(self, widths: Sequence[float], frame_width: int = LAYOUT_SIZE[0]) -> list[Area]:
        """Return the area of each line with text. Its letters are about as high as the font size."""
        lines = zip(self.lines, self.line_tops, widths, strict=True)
        return [
            Area(self.left(width, frame_width), top, width, self.size) for line, top, width in lines if line.strip()
        ]


def line_widths(block: TextBlock, font: Font | None) -> list[float]:
    """Measure each line. Without a readable font the width is an estimate from the number of characters."""
    measured = [font.width(line, block.size) if font else None for line in block.lines]
    return [
        len(line) * block.size * CHAR_WIDTH_RATIO if width is None else width * KERNING_RESERVE
        for line, width in zip(block.lines, measured, strict=True)
    ]


def free_height(platform: Platform, ratio: Ratio = VERTICAL) -> int:
    zones = platform.zones_for(ratio)
    return ratio.height - zones.top - zones.bottom


def place_problem(block: TextBlock, platform: Platform, ratio: Ratio = VERTICAL) -> str | None:
    """Say why a text does not fit between the parts of the frame that the platform covers."""
    free = free_height(platform, ratio)
    if block.place is None or block.height <= free:
        return None
    app = "the apps leave" if platform.name == "all" else f"{platform.name} leaves"
    advice = "use fewer lines, a smaller size or y instead of place"
    return f"the text is {block.height} px high, but {app} only {free} px uncovered, {advice}"


def placed[Block: TextBlock](block: Block, platform: Platform, ratio: Ratio = VERTICAL) -> Block:
    """Turn the name of a place into ``y``. The name decides how much of the uncovered height is above the text."""
    if block.place is None:
        return block
    above = round((free_height(platform, ratio) - block.height) * PLACES[block.place])
    return replace(block, y=platform.zones_for(ratio).top + above, place=None)


def grown[Block: TextBlock](block: Block, factor: float) -> Block:
    return replace(block, size=round(block.size * factor), y=round(block.top * factor))
