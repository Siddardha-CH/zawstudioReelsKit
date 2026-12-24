from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from reelskit.delivery import settings
from reelskit.delivery.profiles import AUTO
from reelskit.film import spec as film
from reelskit.film.providers import get_provider
from reelskit.film.validation import validate_film
from reelskit.motion import spec as motion
from reelskit.project import captions
from reelskit.project.assets import has_license
from reelskit.project.margins import Element, covered, violations
from reelskit.schema import SpecError, read_object
from reelskit.standards import MAX_DURATION_S, MIN_DURATION_S, TARGET_LUFS

REQUIRED_KEYS = ("slug", "format", "resolution", "fps", "duration_s", "elements")


def default_config(slug: str, content: str = AUTO, platform: str = "all") -> dict[str, Any]:
    return {
        "slug": slug,
        "format": "9:16",
        "content": content,
        "platform": platform,
        "resolution": AUTO,
        "fps": AUTO,
        "quality": "standard",
        "duration_s": 30,
        "loudness_lufs": int(TARGET_LUFS),
        "elements": [],
        "lines": [],
    }


KNOWN_KEYS = tuple(default_config("reel"))


def _unknown_keys(config: dict[str, Any]) -> list[str]:
    """Name every field that no command reads, with the closest known name for a typing error."""
    found: list[str] = []
    for key in sorted(set(config) - set(KNOWN_KEYS)):
        close = difflib.get_close_matches(key, KNOWN_KEYS, n=1)
        found.append(f"unknown field: {key}" + (f", did you mean {close[0]}?" if close else ""))
    return found


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_config(config: dict[str, Any]) -> list[str]:
    if missing := [f"missing field: {key}" for key in REQUIRED_KEYS if key not in config]:
        return missing
    errors = _unknown_keys(config)
    if not isinstance(config["slug"], str) or not config["slug"]:
        errors.append("slug must be a text")
    if config["format"] != "9:16":
        errors.append("format must be 9:16")
    errors += settings.problems(config)
    duration = config["duration_s"]
    if not _is_number(duration) or not MIN_DURATION_S <= duration <= MAX_DURATION_S:
        errors.append(f"duration_s must be a number from {MIN_DURATION_S} to {MAX_DURATION_S}")
    if not isinstance(config["elements"], list):
        errors.append("elements must be a list")
    if "loudness_lufs" in config and not _is_number(config["loudness_lufs"]):
        errors.append("loudness_lufs must be a number, such as -14")
    lines = config.get("lines", [])
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        errors.append("lines must be a list of texts")
    return errors


def margin_problems(config: dict[str, Any]) -> list[str]:
    elements: list[Element] = []
    for raw in config["elements"]:
        try:
            vertical = {key: float(raw[key]) for key in ("y", "height") if key in raw}
            elements.append(Element(str(raw["name"]), float(raw["x"]), float(raw["width"]), **vertical))
        except (KeyError, TypeError, ValueError) as error:
            return [f"invalid element {raw!r}: {error}"]
    return violations(elements) + covered(elements, settings.target_platform(config))


def _motion_problems(path: Path) -> list[str]:
    return motion.problems(motion.load_spec(path), Path.cwd())


def _film_problems(path: Path) -> list[str]:
    spec = film.load_spec(path)
    problems = validate_film(spec, Path.cwd())
    try:
        get_provider(spec.provider)
    except ValueError as error:
        problems.append(str(error))
    return [f"film.json: {problem}" for problem in problems]


ENGINES = {"motion.json": _motion_problems, "film.json": _film_problems}


def film_length(project_dir: Path) -> float | None:
    """Return the length of the film that a render would make, or the planned length."""
    path = settings.engine_file(project_dir) or project_dir / "data" / "reel.json"
    value = settings.read_json(path).get("duration" if path.name == "motion.json" else "duration_s")
    return float(value) if isinstance(value, (int, float)) else None


def _captions_problems(path: Path) -> list[str]:
    found = captions.timing_problems(captions.load(path), film_length(path.parents[1]))
    return [f"{path.name}: {problem}" for problem in found]


def _engine_problems(data: Path) -> list[str]:
    problems: list[str] = []
    for name, find in (ENGINES | {captions.FILE_NAME: _captions_problems}).items():
        if (data / name).is_file():
            try:
                problems += find(data / name)
            except SpecError as error:
                problems += error.problems
    return problems


def warnings(project_dir: Path) -> list[str]:
    """Return what a person should look at in a project without problems. It does not stop a render."""
    texts, path = (project_dir / "data" / name for name in (captions.FILE_NAME, "film.json"))
    items = captions.load(texts) if texts.is_file() else []
    notes = [f"{texts.name}: {note}" for note in captions.reading_problems(items)]
    audio = film.load_spec(path).audio if path.is_file() else None
    if audio is not None and not has_license(Path.cwd(), Path(audio.file)):
        advice = "run `reels assets scan` and fill in its license"
        notes.append(f"film.json: {audio.file} has no license in an asset manifest, {advice}")
    return notes


def check_project(project_dir: Path) -> list[str]:
    """Return every problem found in the project's configuration files."""
    path = project_dir / "data" / "reel.json"
    if not path.exists():
        return [f"missing file: {path}"]
    try:
        config = read_object(path)
    except SpecError as error:
        return error.problems
    problems = validate_config(config) or margin_problems(config)
    return problems + _engine_problems(path.parent)
