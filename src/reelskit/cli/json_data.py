"""Values for the ``data`` of ``--json`` that more than one command gives, or that take some work to collect."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from reelskit.delivery.advice import Advice
from reelskit.delivery.profiles import PLATFORMS, Ratio, Size
from reelskit.delivery.settings import Settings, default_for, engine_file, read_json
from reelskit.schema import SpecError
from reelskit.sound.target import LoudnessTarget

REEL_FIELDS = ("content", "platform", "fps", "resolution", "quality", "duration_s", "target_lufs")


def _size(size: Size) -> dict[str, object]:
    return {"size": size.name, "width": size.width, "height": size.height}


def render_settings(settings: Settings) -> dict[str, object]:
    return {
        "fps": settings.fps,
        "fps_source": settings.fps_source,
        **_size(settings.size),
        "size_source": settings.size_source,
        "ratio": settings.ratio.name,
        "quality": settings.quality.name,
        "quality_source": settings.quality_source,
        "platform": settings.platform.name,
    }


def recommendation(advice: Advice) -> dict[str, object]:
    reasons = {"fps_reason": advice.fps_reason, "size_reason": advice.size_reason}
    return {"fps": advice.fps, **_size(advice.size), **reasons}


def loudness_target(target: LoudnessTarget | None) -> dict[str, object]:
    if target is None:
        return {"target_lufs": None, "target_source": None, "tolerance_lu": None}
    return {"target_lufs": target.lufs, "target_source": target.source, "tolerance_lu": target.tolerance_lu}


def _safe_area(platform: str, ratio: Ratio) -> dict[str, int] | None:
    """Return the edges, in layout pixels, between which a project of this platform keeps its elements."""
    known = PLATFORMS.get(platform)
    if known is None:
        return None
    zones = known.zones_for(ratio)
    right, bottom = ratio.width - zones.right, ratio.height - zones.bottom
    return {"left": zones.left, "right": right, "top": zones.top, "bottom": bottom}


def _platforms(platform: object) -> tuple[str, ...]:
    """Name the platforms that the check stands for. A wrong name stands for none."""
    known = PLATFORMS.get(str(platform))
    return () if known is None else known.covers or (known.name,)


def checked_project(
    project: Path,
    ratios: Sequence[Ratio],
    problems: Sequence[str],
    warnings: Sequence[str],
    target: LoudnessTarget | None,
) -> dict[str, object]:
    """Describe a checked project. ``reel`` holds the values as they are written in the file, also the wrong ones.

    ``safe_area`` belongs to the first ratio, which is the own one of the project unless the user chose another.
    """
    try:
        config = read_json(project / "data" / "reel.json")
    except SpecError:
        config = {}
    platform = default_for(config, "platform").value
    areas = {ratio.name: _safe_area(platform, ratio) for ratio in ratios}
    return {
        "project": project,
        "problems": len(problems),
        "warnings": len(warnings),
        "film_file": engine_file(project),
        "reel": {name: config[name] for name in REEL_FIELDS if name in config},
        "safe_area": areas[ratios[0].name],
        "ratios": areas,
        **loudness_target(target),
        "platforms": _platforms(platform),
    }
