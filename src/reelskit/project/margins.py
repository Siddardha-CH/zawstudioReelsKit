from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from reelskit.delivery.profiles import VERTICAL, Platform, Ratio, Zones
from reelskit.standards import SAFE_MARGIN


@dataclass(frozen=True, slots=True)
class Element:
    """Part of the frame in layout pixels. ``y`` and ``height`` are given together, or left out."""

    name: str
    x: float
    width: float
    y: float | None = None
    height: float | None = None

    def __post_init__(self) -> None:
        if (self.y is None) != (self.height is None):
            raise ValueError(f"{self.name}: y and height must be set together")
        if self.width < 0:
            raise ValueError(f"{self.name}: width cannot be negative")
        if self.height is not None and self.height < 0:
            raise ValueError(f"{self.name}: height cannot be negative")


def violations(
    elements: Iterable[Element],
    margin: int = SAFE_MARGIN,
    ratio: Ratio = VERTICAL,
    platform: Platform | None = None,
) -> list[str]:
    """List elements that leave the safe area at the sides, which allows for phones cropping the frame edges.

    With a ``platform`` the buttons that it draws at a side count too.
    """
    zones = platform.zones_for(ratio) if platform else Zones(margin, margin, margin, margin)
    left_limit, right_limit = zones.left, ratio.width - zones.right
    app = platform.does("cover") if platform else ""
    problems: list[str] = []
    for element in elements:
        left, right = element.x, element.x + element.width
        if left < left_limit:
            limit = f"{app} everything left of" if zones.left > margin else "minimum is"
            problems.append(f"{element.name}: left edge at {left:g} px, {limit} {left_limit} px")
        if right > right_limit:
            limit = f"{app} everything right of" if zones.right > margin else "maximum is"
            problems.append(f"{element.name}: right edge at {right:g} px, {limit} {right_limit} px")
    return problems


def covered(elements: Iterable[Element], platform: Platform, ratio: Ratio = VERTICAL) -> list[str]:
    """List elements that end up under the interface of a platform. Elements without a height are skipped."""
    zones = platform.zones_for(ratio)
    top_limit, bottom_limit = zones.top, ratio.height - zones.bottom
    app = platform.does("cover")
    problems: list[str] = []
    for element in elements:
        if element.y is None or element.height is None:
            continue
        top, bottom = element.y, element.y + element.height
        if top < top_limit:
            limit = f"{app} everything above" if zones.top > SAFE_MARGIN else "minimum is"
            problems.append(f"{element.name}: top edge at {top:g} px, {limit} {top_limit} px")
        if bottom > bottom_limit:
            limit = f"{app} everything below" if zones.bottom > SAFE_MARGIN else "maximum is"
            problems.append(f"{element.name}: bottom edge at {bottom:g} px, {limit} {bottom_limit} px")
    return problems
