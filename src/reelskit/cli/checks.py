from __future__ import annotations

from pathlib import Path

from reelskit.cli import console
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
    """Refuse a film that breaks a rule or names a missing file. Every command that draws a film calls this first.

    It also names the addresses outside the film that the page may use, because such a film can change by itself.
    """
    root = Path.cwd()
    problems = validate_film(spec, root) if isinstance(spec, FilmSpec) else motion.problems(spec, root)
    if problems:
        raise ValueError("; ".join(problems))
    if isinstance(spec, motion.MotionSpec) and spec.allow_network:
        console.warning(f"motion.json allows the film page to use {', '.join(spec.allow_network)}")
