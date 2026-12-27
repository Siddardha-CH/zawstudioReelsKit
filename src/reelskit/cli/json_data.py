"""Values for the ``data`` of ``--json`` that more than one command gives, or that take some work to collect."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from reelskit.delivery.advice import Advice
from reelskit.delivery.profiles import PLATFORMS, Size
from reelskit.delivery.settings import Settings, engine_file, read_json
from reelskit.schema import SpecError
from reelskit.sound.target import LoudnessTarget
from reelskit.standards import LAYOUT_SIZE, SAFE_MARGIN

REEL_FIELDS = ("content", "platform", "fps", "resolution", "quality", "duration_s", "target_lufs")


def _size(size: Size) -> dict[str, object]:
    return {"size": size.name, "width": size.width, "height": size.height}


def render_settings(settings: Settings) -> dict[str, object]:
    return {
        "fps": settings.fps,
        "fps_source": settings.fps_source,
        **_size(settings.size),
        "size_source": settings.size_source,
        "quality": settings.quality.name,
        "platform": settings.platform.name,
    }


def recommendation(advice: Advice) -> dict[str, object]:
    reasons = {"fps_reason": advice.fps_reason, "size_reason": advice.size_reason}
    return {"fps": advice.fps, **_size(advice.size), **reasons}


def loudness_target(target: LoudnessTarget | None) -> dict[str, object]:
    if target is None:
        return {"target_lufs": None, "target_source": None, "tolerance_lu": None}
    return {"target_lufs": target.lufs, "target_source": target.source, "tolerance_lu": target.tolerance_lu}


def _safe_area(platform: object) -> dict[str, int] | None:
    """Return the edges, in layout pixels, between which a project of this platform keeps its elements."""
    known = PLATFORMS.get(str(platform))
    if known is None:
        return None
    width, height = LAYOUT_SIZE
    top, bottom = known.zones.top, height - known.zones.bottom
    return {"left": SAFE_MARGIN, "right": width - SAFE_MARGIN, "top": top, "bottom": bottom}


def checked_project(
    project: Path, problems: Sequence[str], warnings: Sequence[str], target: LoudnessTarget | None
) -> dict[str, object]:
    """Describe a checked project. ``reel`` holds the values as they are written in the file, also the wrong ones."""
    try:
        config = read_json(project / "data" / "reel.json")
    except SpecError:
        config = {}
    return {
        "project": project,
        "problems": len(problems),
        "warnings": len(warnings),
        "film_file": engine_file(project),
        "reel": {name: config[name] for name in REEL_FIELDS if name in config},
        "safe_area": _safe_area(config.get("platform", "all")),
        **loudness_target(target),
    }
