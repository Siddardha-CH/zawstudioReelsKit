from __future__ import annotations

from pathlib import Path

from reelskit.cli import console
from reelskit.delivery.profiles import Platform
from reelskit.delivery.settings import engine_file
from reelskit.film.captions import covered_captions
from reelskit.film.spec import FilmSpec
from reelskit.film.validation import validate_film
from reelskit.motion import spec as motion
from reelskit.project.results import finished_film
from reelskit.schema import SpecError
from reelskit.shell import quoted


def require_engine_file(project: Path) -> Path:
    path = engine_file(project)
    if path is None:
        raise FileNotFoundError(f"no motion.json or film.json in {project / 'data'}")
    return path


def find_film(path: Path) -> Path:
    """Accept a film, or a project folder with a rendered film."""
    if not path.is_dir():
        return path
    film = finished_film(path)
    if not film.is_file():
        command = f"reels render {quoted(path)}"
        raise FileNotFoundError(f"there is no {film}, run `{command}` first or name another film")
    return film


def film_problems(spec: motion.MotionSpec | FilmSpec) -> list[str]:
    """Name every broken rule and missing file that stops a render."""
    root = Path.cwd()
    return validate_film(spec, root) if isinstance(spec, FilmSpec) else motion.problems(spec, root)


def require_renderable(spec: motion.MotionSpec | FilmSpec) -> None:
    """Refuse a film that breaks a rule or names a missing file. Every command that draws a film calls this first."""
    if problems := film_problems(spec):
        raise SpecError(problems)
    if isinstance(spec, motion.MotionSpec):
        name_access(spec)


def warn_about_platform(spec: FilmSpec, platform: Platform) -> None:
    """Name the texts of a film that the buttons of its platform cover. It is drawn anyway, as it may be meant so."""
    root = Path.cwd()
    for problem in validate_film(spec, root, platform) + covered_captions(spec, root, platform):
        console.warning(f"film.json: {problem}")


def name_access(spec: motion.MotionSpec) -> None:
    """Print what the page may use outside the film, because these lists can come with a foreign project."""
    if spec.allow_network:
        console.warning(f"motion.json allows the film page to use {', '.join(spec.allow_network)}")
    if spec.allow_folders:
        console.show(f"The film page may also read: {', '.join(spec.allow_folders)}")
