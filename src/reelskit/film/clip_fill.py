"""The space around a clip that shows its whole picture: its own blurred copy, a color, a gradient or a picture."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self

from reelskit.project.workspace import THEME
from reelskit.standards import FILL_BLUR, FILL_BRIGHTNESS, MIN_CLIP_HEIGHT

FILLS: dict[str, tuple[str, ...]] = {
    "blur": (),
    "color": ("fill_color",),
    "gradient": ("fill_color", "fill_end_color"),
    "image": ("fill_image",),
}
BLUR_SIDE = 135
_COLOR = re.compile("#[0-9A-Fa-f]{6}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Fill:
    """Fields of a clip with the fit ``contain``. Without ``fill`` it stands on the background of the film.

    ``y`` is the top of the clip, and without it the clip is in the middle.
    """

    fill: str | None = None
    fill_color: str | None = None
    fill_end_color: str | None = None
    fill_image: str | None = None
    y: int | None = None

    def check_fill(self, fit: str) -> None:
        given = [name for name in Fill.__dataclass_fields__ if getattr(self, name) is not None]
        if given and fit != "contain":
            raise ValueError(f"{', '.join(given)}: only for a clip with the fit contain, not {fit}")
        if self.fill is not None and self.fill not in FILLS:
            raise ValueError(f"unknown fill '{self.fill}', use one of: {', '.join(FILLS)}")
        needed = FILLS.get(self.fill or "", ())
        if unused := [name for name in given if name.startswith("fill_") and name not in needed]:
            owner = f"with the fill {self.fill}" if self.fill else "without a fill"
            raise ValueError(f"{', '.join(unused)}: not used {owner}")
        if missing := [name for name in needed if name not in given]:
            advice = "" if self.fill == "image" else f", or more colors in {THEME.as_posix()}"
            raise ValueError(f"the fill {self.fill} needs {' and '.join(missing)}{advice}")

    def grown(self, factor: float) -> Self:
        return self if self.y is None else replace(self, y=round(self.y * factor))

    @property
    def top(self) -> str:
        """Return the top edge of the clip for the filter ``overlay``."""
        return "(H-h)/2" if self.y is None else str(self.y)

    def problems(self, root: Path, frame_height: int) -> list[str]:
        """Return what stops the space around the clip from being filled."""
        found: list[str] = []
        lowest = frame_height - MIN_CLIP_HEIGHT
        if self.y is not None and not 0 <= self.y <= lowest:
            found.append(f"the y of the clip is {self.y}, it must be from 0 to {lowest} px")
        if self.fill_image is not None and not (root / self.fill_image).is_file():
            found.append(f"missing fill image: {self.fill_image} (put it in work/assets/photos)")
        return found


def _with_colors(scene: Any, colors: Iterable[str]) -> Any:
    clip = scene.get("clip") if isinstance(scene, dict) else None
    if not isinstance(clip, dict) or not isinstance(clip.get("fill"), str):
        return scene
    needed = [name for name in FILLS.get(clip["fill"], ()) if name.endswith("_color")]
    missing = [name for name in needed if clip.get(name) is None]
    given = {str(clip[name]).upper() for name in needed if name not in missing}
    unused = [color for color in colors if color not in given]
    return scene | {"clip": clip | dict(zip(missing, unused, strict=False))} if missing else scene


def with_project_colors(film: Any, brand: Sequence[str]) -> Any:
    """Add the colors that a fill leaves out to the data of ``film.json``.

    The first unused color of the brand is taken, and after the last one the background of the film.
    """
    scenes = film.get("scenes") if isinstance(film, dict) else None
    if not isinstance(scenes, list):
        return film
    known = (*brand, str(film.get("background")))
    colors = dict.fromkeys(color.upper() for color in known if _COLOR.fullmatch(color))
    return film | {"scenes": [_with_colors(scene, colors) for scene in scenes]}


def image_file(number: int) -> str:
    """Name the copy of a fill image in the render directory after the number of its clip."""
    return f"fill{number}.png"


def blur_size(size: tuple[int, int]) -> tuple[int, int]:
    """Return a small frame of the same shape. To blur it is fast and looks the same in every output size."""
    width, height = (round(side * BLUR_SIDE / min(size)) for side in size)
    return width, height


def background(clip: Fill, cover: Sequence[str], size: tuple[int, int], fps: int, number: int) -> list[str]:
    """Return the filters that make the background. ``cover`` scales a picture until it covers its frame.

    ``gradients`` turns its gradient from picture to picture, so only its first one is shown.
    """
    width, height = size
    if clip.fill == "blur":
        darker = ":".join(f"{color}=val*{FILL_BRIGHTNESS}" for color in "rgb")
        blur = f"gblur=sigma={FILL_BLUR * BLUR_SIDE:g}"
        return [*cover, "format=gbrp", blur, f"scale={width}:{height}", f"lutrgb={darker}", "format=rgb24"]
    still = ["format=rgb24", "loop=loop=-1:size=1", f"settb=1/{fps}", "setpts=N"]
    if clip.fill == "image":
        return [f"movie={image_file(number)}", *cover, *still]
    frame = f"s={width}x{height}:r={fps}"
    if clip.fill == "color":
        return [f"color=c={clip.fill_color}:{frame}", "format=rgb24"]
    down = f"x0=0:y0=0:x1=0:y1={height - 1}"
    return [f"gradients={frame}:c0={clip.fill_color}:c1={clip.fill_end_color}:{down}", *still]


def on_background(clip: Fill, picture: Sequence[str], behind: Sequence[str], number: int) -> str:
    """Return the filters that put a clip on its background. A blurred one starts from a copy of the clip."""
    front, back, whole, copy = (f"[{name}{number}]" for name in ("front", "back", "whole", "copy"))
    fork, source = (f"split{whole}{copy};{whole}", copy) if clip.fill == "blur" else ("", "")
    return (
        f"{fork}{','.join(picture)}{front};{source}{','.join(behind)}{back};"
        f"{back}{front}overlay=x=(W-w)/2:y={clip.top}:shortest=1:format=rgb"
    )
