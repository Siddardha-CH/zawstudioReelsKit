"""Turns a text film into the shape of another ratio, so that its texts are written only once."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from reelskit.delivery.profiles import Platform, Ratio
from reelskit.film.layout import BOX_PADDING_Y, TextBlock, free_height, own_values, placed
from reelskit.standards import MAX_CAPTION_LINES

if TYPE_CHECKING:
    from reelskit.film.spec import Box, Captions, Scene


def _along(start: int, length: int, old: int, new: int, shift: int) -> tuple[int, int]:
    """Move one side of a box. A box that touches an edge of the frame keeps it, and a full one stays full."""
    at_start, at_end = start == 0, start + length == old
    if at_start and at_end:
        return 0, new
    if at_start:
        return 0, length
    return start + (new - old if at_end else shift), length


@dataclass(frozen=True, slots=True)
class Change:
    """Step from the ratio in which a film is written to the ratio that is rendered.

    The parts of a scene keep their sizes and distances and move together, to the same place between the covered parts
    of the frame. A position in ``ratios`` wins over that, and a new ``y`` or ``place`` of a text takes the other parts
    along.
    """

    base: Ratio
    target: Ratio
    platform: Platform

    def _own(self, item: Scene | TextBlock | Captions) -> dict[str, Any]:
        position = item.ratios.get(self.target.name)
        return {} if position is None else own_values(position)

    def _down(self, top: int, height: int) -> int:
        """Return how far a part of this height moves to keep its share of the free height above it."""
        old, new = self.platform.zones_for(self.base), self.platform.zones_for(self.target)
        spare = free_height(self.platform, self.base) - height
        share = min(max((top - old.top) / spare, 0), 1) if spare > 0 else 0
        return new.top + round(share * max(free_height(self.platform, self.target) - height, 0)) - top

    def _span(self, scene: Scene) -> tuple[int, int] | None:
        """Return the top and bottom of all parts that move together. A logo or a clip counts only with its top."""
        own = self._own(scene)
        texts = [replace(block, ratios={}, **self._own(block)) for block in _texts(scene)]
        parts = [(block.top, block.top + block.height) for block in texts if block.place is None]
        if "boxes" not in own:
            inner = (box for box in scene.boxes if box.y > 0 and box.y + box.h < self.base.height)
            parts += [(box.y, box.y + box.h) for box in inner]
        if scene.logo and "logo" not in own:
            parts.append((scene.logo.y, scene.logo.y))
        if scene.clip and scene.clip.y is not None:
            parts.append((scene.clip.y, scene.clip.y))
        return (min(top for top, _ in parts), max(bottom for _, bottom in parts)) if parts else None

    def _has_own_y(self, scene: Scene) -> bool:
        return any(self._own(block).get("y") is not None for block in _texts(scene))

    def _given_shift(self, scene: Scene) -> int | None:
        """Return how far the first text with an own height moves, from where it is drawn to where it will be drawn."""
        found = ((block, self._own(block)) for block in _texts(scene))
        return next((self._drawn_shift(block, own) for block, own in found if "y" in own), None)

    def _drawn_shift(self, block: TextBlock, own: dict[str, Any]) -> int:
        moved = placed(replace(block, ratios={}, **own), self.platform, self.target)
        return moved.top - placed(block, self.platform, self.base).top

    def _shift(self, scene: Scene) -> tuple[int, int]:
        spare = self.target.width - self.base.width
        align = next((block.align for block in _texts(scene)), "center")
        right = {"left": 0, "center": spare // 2, "right": spare}[align]
        if (given := self._given_shift(scene)) is not None:
            return right, given
        span = None if self.base == self.target else self._span(scene)
        return right, self._down(span[0], span[1] - span[0]) if span else 0

    def _text[Block: TextBlock](self, block: Block, down: int) -> Block:
        own = self._own(block)
        if down and "y" not in own and block.place is None:
            own["y"] = block.top + down
        return replace(block, ratios={}, **own)

    def _box(self, box: Box, right: int, down: int) -> Box:
        x, w = _along(box.x, box.w, self.base.width, self.target.width, right)
        y, h = _along(box.y, box.h, self.base.height, self.target.height, down)
        return replace(box, x=x, y=y, w=w, h=h)

    def scene(self, scene: Scene) -> Scene:
        own = self._own(scene)
        right, down = self._shift(scene)
        if scene.texts:
            texts = tuple(self._text(block, down) for block in scene.texts)
            moved = replace(scene, ratios={}, **own, texts=texts)
        else:
            moved = self._text(scene, down)
        if "boxes" not in own:
            moved = replace(moved, boxes=tuple(self._box(box, right, down) for box in scene.boxes))
        if scene.logo and "logo" not in own:
            moved = replace(moved, logo=replace(scene.logo, x=scene.logo.x + right, y=scene.logo.y + down))
        if scene.clip and scene.clip.y is not None:
            moved = replace(moved, clip=replace(scene.clip, y=scene.clip.y + down))
        return moved

    def captions(self, style: Captions) -> Captions:
        """Move the captions as one text of two lines, the most that a caption should have."""
        own = self._own(style)
        if "y" not in own and self.base != self.target:
            size = own.get("size", style.size)
            above = round(size * BOX_PADDING_Y) if style.box_color else 0
            lines = TextBlock(text="\n".join("X" * MAX_CAPTION_LINES), size=size)
            own["y"] = style.y + self._down(style.y - above, lines.height + 2 * above)
        return replace(style, ratios={}, **own)

    def problems(self, scenes: Sequence[Scene]) -> list[str]:
        """Name every scene whose parts are too high to keep their distances in the new shape."""
        free = free_height(self.platform, self.target)
        app = "the apps leave" if self.platform.name == "all" else f"{self.platform.name} leaves"
        found: list[str] = []
        for number, scene in enumerate(scenes, start=1):
            span = None if self.base == self.target else self._span(scene)
            if span and span[1] - span[0] > free and not self._has_own_y(scene):
                size = f"its texts and boxes are {span[1] - span[0]} px high together"
                advice = f"set their positions for {self.target.name} in ratios"
                found.append(f"scene {number}: {size}, but {app} only {free} px uncovered, {advice}")
        return found

    def composition_problem(self) -> str:
        width, height = self.target.layout
        own, wanted = self.base.name, self.target.name
        kept = f'"format" in reel.json has to be "{own}" too'
        other = f'{wanted} needs a film of its own with an HTML file, size [{width}, {height}] and "format": "{wanted}"'
        return f"the composition is a {own} page and cannot change its shape: {kept}, and {other}"


def _texts(scene: Scene) -> Sequence[TextBlock]:
    return scene.texts or ((scene,) if scene.text.strip() else ())
