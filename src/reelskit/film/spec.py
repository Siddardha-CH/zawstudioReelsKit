from __future__ import annotations

import re
from dataclasses import dataclass, replace
from math import log10
from pathlib import Path
from typing import Any

from reelskit.schema import build, read_object
from reelskit.standards import DEFAULT_FADE_S, LAYOUT_SIZE, TARGET_LUFS

COMPOSITION_DEFAULTS = {
    "provider": "hyperframes",
    "size": list(LAYOUT_SIZE),
    "background": "#000000",
    "font": "",
    "scenes": [],
}
CHAR_WIDTH_RATIO = 0.56
_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def is_hex_color(value: str) -> bool:
    return _HEX_COLOR.match(value) is not None


@dataclass(frozen=True, slots=True)
class Box:
    x: int
    y: int
    w: int
    h: int
    color: str

    def __post_init__(self) -> None:
        if not is_hex_color(self.color):
            raise ValueError(f"invalid box color: {self.color}")
        if self.w <= 0 or self.h <= 0:
            raise ValueError("a box needs a positive width and height")


@dataclass(frozen=True, slots=True)
class Logo:
    x: int
    y: int
    w: int


@dataclass(frozen=True, slots=True)
class Scene:
    start: float
    end: float
    text: str
    size: int = 96
    color: str = "#FFFFFF"
    y: int = 860
    fade_s: float = DEFAULT_FADE_S
    font: str | None = None
    boxes: tuple[Box, ...] = ()
    logo: Logo | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError(f"scene '{self.text[:20]}': start must be lower than end")
        if not self.text.strip():
            raise ValueError("scene text cannot be empty")
        if not is_hex_color(self.color):
            raise ValueError(f"invalid color: {self.color}")

    @property
    def lines(self) -> list[str]:
        return self.text.splitlines()

    def estimated_width(self) -> float:
        """Estimate the widest line in pixels from the average glyph width."""
        return max(map(len, self.lines)) * self.size * CHAR_WIDTH_RATIO


@dataclass(frozen=True, slots=True)
class Audio:
    """Own music or voice. ``volume`` is applied after the loudness target, so 0.5 makes the film 6 dB quieter."""

    file: str
    start_s: float = 0
    volume: float = 1
    fade_in_s: float = 0
    fade_out_s: float = 0

    def __post_init__(self) -> None:
        if not 0 < self.volume <= 1:
            raise ValueError("volume must be above 0 and at most 1")
        if min(self.start_s, self.fade_in_s, self.fade_out_s) < 0:
            raise ValueError("start_s, fade_in_s and fade_out_s cannot be negative")


@dataclass(frozen=True, slots=True)
class FilmSpec:
    """Text film made of scenes, or a HyperFrames film whose picture and sound come from its ``composition``."""

    duration_s: float
    size: tuple[int, int]
    background: str
    font: str
    scenes: tuple[Scene, ...]
    fps: int = 30
    provider: str = "ffmpeg"
    audio_lufs: float = TARGET_LUFS
    logo: str | None = None
    audio: Audio | None = None
    composition: str | None = None

    @property
    def expected_lufs(self) -> float:
        """Loudness of the finished film, with the volume of its own audio."""
        return self.audio_lufs + (20 * log10(self.audio.volume) if self.audio else 0)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FilmSpec:
        """Read ``film.json``. A film with a composition needs no background, font or scenes."""
        return build(cls, COMPOSITION_DEFAULTS | data if data.get("composition") else data, "film.json")

    def scaled(self, factor: float) -> FilmSpec:
        """Return the film with every position and font size multiplied, so that text stays sharp at any size."""

        def grow(value: int) -> int:
            return round(value * factor)

        scenes = tuple(
            replace(
                scene,
                size=grow(scene.size),
                y=grow(scene.y),
                boxes=tuple(Box(grow(box.x), grow(box.y), grow(box.w), grow(box.h), box.color) for box in scene.boxes),
                logo=Logo(grow(scene.logo.x), grow(scene.logo.y), grow(scene.logo.w)) if scene.logo else None,
            )
            for scene in self.scenes
        )
        return replace(self, size=(grow(self.size[0]), grow(self.size[1])), scenes=scenes)

    @property
    def fonts(self) -> dict[str, str]:
        """Map each font path to its file name inside the render directory."""
        paths = dict.fromkeys([self.font, *(scene.font for scene in self.scenes if scene.font)])
        return {path: f"font{index}.ttf" for index, path in enumerate(paths)}


def load_spec(path: Path) -> FilmSpec:
    return FilmSpec.from_dict(read_object(path))
