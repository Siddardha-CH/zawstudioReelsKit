from __future__ import annotations

from pathlib import Path

from reelskit.delivery.settings import engine_file
from reelskit.film.spec import FilmSpec
from reelskit.film.validation import validate_film
from reelskit.motion import spec as motion


def require_engine_file(project: Path) -> Path:
    path = engine_file(project)
    if path is None:
        raise FileNotFoundError(f"no motion.json or film.json in {project / 'data'}")
    return path


def require_renderable(spec: motion.MotionSpec | FilmSpec) -> None:
    """Refuse a film that breaks a rule or names a missing file. Every command that draws a film calls this first."""
    root = Path.cwd()
    problems = validate_film(spec, root) if isinstance(spec, FilmSpec) else motion.problems(spec, root)
    if problems:
        raise ValueError("; ".join(problems))
