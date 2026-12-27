from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from reelskit.defaults import Value, choose
from reelskit.delivery.advice import Advice, advise
from reelskit.delivery.footage import Footage, scan
from reelskit.delivery.picture_check import Part, allowed_parts
from reelskit.delivery.profiles import (
    AUTO,
    CONTENT,
    PLATFORMS,
    QUALITIES,
    RATIOS,
    SIZES,
    VERTICAL,
    Content,
    Platform,
    Quality,
    Ratio,
    Size,
    parse_size,
    pick,
)
from reelskit.schema import SpecError, read_object
from reelskit.sound.target import target_problems
from reelskit.standards import FRAME_RATES

ENGINE_FILES = ("motion.json", "film.json")
YOUR_CHOICE = "your choice"
IN_REEL = "set in reel.json"


@dataclass(frozen=True, slots=True)
class Choice:
    """Settings given on the command line. They win over every file."""

    fps: int | None = None
    size: str | None = None
    quality: str | None = None
    ratio: str | None = None
    platform: str | None = None


@dataclass(frozen=True, slots=True)
class Settings:
    """Final render settings. The sources say where a value came from.

    ``footage_warnings`` names the recordings that the recommendation could not use. ``others`` are the platforms that
    get the same film as ``platform`` in an export.
    """

    fps: int
    size: Size
    quality: Quality
    platform: Platform
    fps_source: str
    size_source: str
    quality_source: str
    footage_warnings: tuple[str, ...] = ()
    allowed_parts: tuple[Part, ...] = ()
    ratio: Ratio = VERTICAL
    others: tuple[Platform, ...] = ()

    def __str__(self) -> str:
        quality = f"{self.quality.name} quality ({self.quality_source})"
        return f"{self.fps} fps ({self.fps_source}), {self.size} ({self.size_source}), {quality}"


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object. A missing file counts as empty."""
    return read_object(path) if path.is_file() else {}


def engine_file(project: Path) -> Path | None:
    paths = (project / "data" / name for name in ENGINE_FILES)
    return next((path for path in paths if path.is_file()), None)


def _content(config: Mapping[str, Any]) -> Content | None:
    return pick({AUTO: None, **CONTENT}, str(config.get("content", AUTO)), "content")


def default_for(config: Mapping[str, Any], name: str, option: str | None = None) -> Value:
    """Return a setting that ``reels.toml`` can hold. The command option and ``reel.json`` win over it."""
    written = str(config[name]) if name in config else None
    return choose(name, (option, YOUR_CHOICE), (written, IN_REEL))


def target_platform(config: Mapping[str, Any]) -> Platform:
    return pick(PLATFORMS, default_for(config, "platform").value, "platform")


def target_ratio(config: Mapping[str, Any], option: str | None = None) -> Ratio:
    """Return the shape of the film: the option of the command, or the own shape of the project."""
    return pick(RATIOS, option, "ratio") if option else own_ratio(config)


def own_ratio(config: Mapping[str, Any]) -> Ratio:
    """Return the shape that a project has without an option. A wrong ``format`` has its own message in a check."""
    return RATIOS.get(str(config.get("format")), VERTICAL)


def problems(config: Mapping[str, Any]) -> list[str]:
    """Return the delivery fields of ``reel.json`` that hold unknown values."""
    found: list[str] = []
    if str(config.get("format", VERTICAL.name)) not in RATIOS:
        found.append(f"format must be one of: {', '.join(RATIOS)}")
    if config.get("fps", AUTO) not in (AUTO, *FRAME_RATES):
        found.append(f"fps must be one of: {AUTO}, {', '.join(map(str, FRAME_RATES))}")
    if not isinstance(config.get("loop", False), bool):
        found.append("loop must be true or false")
    found += target_problems("target_lufs", config.get("target_lufs"))
    for check in (
        lambda: parse_size(config.get("resolution", AUTO), "resolution"),
        lambda: _content(config),
        lambda: target_platform(config),
        lambda: pick(QUALITIES, str(config.get("quality", "standard")), "quality"),
    ):
        try:
            check()
        except ValueError as error:
            found.append(str(error))
    return found


def recommend(
    project: Path,
    content: str | None = None,
    platform: str | None = None,
    ratio: Ratio | None = None,
    look: Callable[[Path], Footage] | None = None,
) -> Advice:
    """Recommend settings for a project. ``look`` replaces the analysis of the footage, for example by its result."""
    config = read_json(project / "data" / "reel.json")
    config |= {key: value for key, value in (("content", content), ("platform", platform)) if value is not None}
    footage = (look or scan)(project / "video")
    advice = advise(_content(config), target_platform(config), footage.clips, ratio or own_ratio(config))
    return replace(advice, footage_warnings=footage.warnings)


def _first(*options: tuple[Any, str]) -> tuple[Any, str]:
    return next((option for option in options if option[0] is not None), (None, ""))


def resolve(
    project: Path, choice: Choice, advice: Advice | None = None, look: Callable[[Path], Footage] | None = None
) -> Settings:
    """Pick each setting from the command line, the engine file, ``reel.json`` or the recommendation, in that order.

    The footage is analysed only when a setting is still open. A draft is small, but one that only ``reels.toml`` asks
    for keeps the resolution of ``reel.json``.
    """
    config = read_json(project / "data" / "reel.json")
    if choice.platform is not None:
        config["platform"] = choice.platform
    if found := problems(config):
        raise SpecError([f"reel.json: {problem}" for problem in found])
    allowed = allowed_parts(config)
    path = engine_file(project)
    engine = read_json(path) if path else {}
    if path and not isinstance(engine.get("fps", 0), (int, float)):
        raise SpecError([f"{path.name}: fps must be a whole number"])
    chosen = default_for(config, "quality", choice.quality)
    quality = pick(QUALITIES, chosen.value, "quality")

    fps, fps_source = _first(
        (choice.fps, YOUR_CHOICE),
        (engine.get("fps"), f"set in {path.name if path else ''}"),
        (None if config.get("fps", AUTO) == AUTO else config["fps"], IN_REEL),
    )
    draft = (SIZES["720p"] if quality.name == "draft" else None, "draft")
    resolution = (parse_size(config.get("resolution", AUTO)), IN_REEL)
    from_defaults = chosen.source not in (YOUR_CHOICE, IN_REEL)
    size, size_source = _first(
        (parse_size(choice.size or AUTO), YOUR_CHOICE),
        *((resolution, draft) if from_defaults else (draft, resolution)),
    )
    ratio = target_ratio(config, choice.ratio)
    if fps is None or size is None:
        advice = advice or recommend(project, platform=choice.platform, ratio=ratio, look=look)
        fps, fps_source = _first((fps, fps_source), (advice.fps, "recommended"))
        size, size_source = _first((size, size_source), (advice.size, "recommended"))
    warnings = advice.footage_warnings if advice else ()
    sources = (fps_source, size_source, chosen.source)
    return Settings(int(fps), size.shaped(ratio), quality, target_platform(config), *sources, warnings, allowed, ratio)
