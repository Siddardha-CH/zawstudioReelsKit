"""Tables and notes about the platforms that the kit knows."""

from __future__ import annotations

from reelskit.cli import console
from reelskit.delivery.platform_limits import listed, origin
from reelskit.delivery.profiles import PLATFORMS, Platform

NOT_STATED = "not stated"
CHOICE_HELP = f"where the film will be published, all means {listed(PLATFORMS['all'].covers, 'and')} (default: all)"


def _limit(value: float | None, unit: str) -> str:
    return NOT_STATED if value is None else f"{value:g} {unit}"


def _range(low: float | None, high: float | None, unit: str) -> str:
    if high is None:
        return NOT_STATED if low is None else f"from {low:g} {unit}"
    return f"up to {high:g} {unit}" if low is None else f"{low:g} to {high:g} {unit}"


def _limits(platform: Platform) -> tuple[str, ...]:
    return (
        platform.name,
        _limit(platform.max_width, "px"),
        _limit(platform.max_mbps, "Mbps"),
        _limit(platform.max_megabytes, "MB"),
        _range(platform.min_s, platform.max_s, "s"),
        _range(platform.min_fps, platform.max_fps, "fps"),
        ", ".join(platform.ratios) or "every shape",
        ", ".join(platform.formats),
        _limit(platform.target_lufs, "LUFS"),
    )


def _zones(platform: Platform) -> tuple[str, ...]:
    zones = platform.zones
    return (
        platform.name,
        f"{zones.top} / {zones.bottom} px",
        f"{zones.left} / {zones.right} px" if zones.left or zones.right else NOT_STATED,
        platform.zones_basis,
        str(platform.checked),
    )


def tables() -> list[str]:
    limits = ("Platform", "Max width", "Max bitrate", "Max file", "Length", "Frame rate", "Shapes", "Files", "Loudness")
    zones = ("Platform", "Covered top / bottom", "Left / right", "Zones are", "Read on")
    sources = [(platform.name, source) for platform in PLATFORMS.values() for source in platform.sources]
    return [
        console.table(limits, [_limits(platform) for platform in PLATFORMS.values()]),
        console.table(zones, [_zones(platform) for platform in PLATFORMS.values()]),
        console.table(("Platform", "Source"), sources),
        "\n".join(_notes(PLATFORMS["all"])),
    ]


def _notes(platform: Platform) -> list[str]:
    return [f"Note: {note}." for note in origin(platform)]


def explain(platform: Platform) -> None:
    """Say which platforms the limits belong to, when the name alone does not tell it."""
    console.provide(platforms=platform.covers or (platform.name,))
    for note in _notes(platform):
        print(note)
