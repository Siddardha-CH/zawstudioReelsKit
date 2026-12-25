"""The state of every project for ``reels list``.

It comes from the files of a project and from the event log. No check and no render runs here.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from reelskit.delivery import settings
from reelskit.film import spec as film
from reelskit.integrations.events import Event, EventLog
from reelskit.motion import spec as motion
from reelskit.project import workspace
from reelskit.project.scaffold import path_from_run_folder, run_folder
from reelskit.schema import SpecError, read_object

STATUSES = ("damaged", "failed", "outdated", "unchecked", "passed")
RESULTS = {"check_passed": "passed", "check_failed": "failed", "render_finished": "finished", "render_failed": "failed"}
STOPPED = "stopped by the user"
PATH_FIELDS = frozenset({"page", "score", "composition", "font", "logo", "file"})
GENERATED_FOLDERS = frozenset({"__pycache__", "node_modules"})
LOG_PRECISION_S = 1


@dataclass(frozen=True, slots=True)
class Outcome:
    """How the last check or render ended. ``outdated`` means that the project changed after it started."""

    result: str
    at: datetime
    outdated: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Project:
    """One row of the list. ``problem`` says why a project cannot be read, None means unknown everywhere else."""

    name: str
    folder: str
    engine: str | None
    length_s: float | None
    platform: str | None
    film: str | None
    render: Outcome | None
    check: Outcome | None
    problem: str | None

    @property
    def status(self) -> str:
        """Sum up the project in one word. An outdated result says nothing about the project of today."""
        if self.problem is not None:
            return "damaged"
        if any(outcome.result == "failed" and not outcome.outdated for outcome in (self.check, self.render) if outcome):
            return "failed"
        if self.check is None:
            return "unchecked"
        return "outdated" if self.check.outdated else "passed"


@dataclass(frozen=True, slots=True)
class _Entry:
    """A finished piece of work. ``started`` is the last moment at which a change of a source could still count."""

    result: str
    at: datetime
    started: float
    detail: str = ""

    def seen_after(self, change: float) -> Outcome:
        return Outcome(self.result, self.at, change >= self.started + LOG_PRECISION_S, self.detail)


@dataclass(slots=True)
class _Film:
    engine: str | None = None
    length_s: float | None = None
    files: tuple[Path, ...] = ()


type _History = dict[tuple[str, str], _Entry]
"""The last event of every kind for every folder, seen from the folder where ``reels`` runs."""


@cache
def _key(name: str) -> str:
    """Make names equal that lead to the same folder: Windows ignores case, macOS can split letters and accents."""
    return os.path.normcase(unicodedata.normalize("NFC", name))


def record_check(project: Path, problems: Sequence[str]) -> None:
    """Write the result of a check to the event log. A folder that does not exist is no project."""
    if not project.is_dir():
        return
    properties: dict[str, str | int | float | bool] = {"folder": path_from_run_folder(project)}
    if problems:
        properties["problems"] = len(problems)
    name = "check_failed" if problems else "check_passed"
    event = Event(name, Path(os.path.abspath(project)).name, properties)
    EventLog(Path.cwd() / workspace.EVENTS).append(event)


def _detail(properties: Mapping[Any, Any]) -> str:
    count = properties.get("problems")
    if count is None:
        return str(properties.get("reason", ""))
    return "1 problem" if count == 1 else f"{count} problems"


def _entry(event: str, moment: str, properties: Mapping[Any, Any]) -> _Entry | None:
    try:
        at = datetime.fromisoformat(moment).astimezone(UTC)
    except ValueError, OverflowError, OSError:
        return None
    seconds = properties.get("seconds", 0)
    started = at.timestamp() - (seconds if isinstance(seconds, (int, float)) else 0)
    return _Entry(RESULTS[event], at, started, _detail(properties))


def _history(records: Sequence[Mapping[str, Any]]) -> _History:
    """Keep the last check and the last full render of every project. Stopped renders and previews say nothing."""
    last: _History = {}
    for record in reversed(records):
        match record:
            case {
                "event": str(event),
                "occurred_at": str(moment),
                "properties": {"folder": str(folder), **properties},
            } if event in RESULTS and not properties.get("preview") and properties.get("reason") != STOPPED:
                key = (event.partition("_")[0], _key(folder))
                if key not in last and (entry := _entry(event, moment, properties)) is not None:
                    last[key] = entry
    return last


@contextmanager
def _noted(problems: list[str]) -> Iterator[None]:
    """Collect what is wrong with one project, so that the others are still listed."""
    try:
        yield
    except SpecError as error:
        problems += error.problems
    except OSError as error:
        problems.append(f"cannot read {Path(error.filename or 'the project').name}: {error.strerror or error}")
    except RecursionError:
        problems.append("a JSON file has too many brackets inside each other")
    except (ValueError, OverflowError) as error:
        problems.append(str(error))


def _platform(project: Path) -> str:
    path = project / "data" / "reel.json"
    if not path.is_file():
        raise SpecError(["missing file: data/reel.json"])
    config = read_object(path)
    if found := settings.problems(config):
        raise SpecError([f"{path.name}: {problem}" for problem in found])
    return settings.target_platform(config).name


def _named_files(value: object) -> Iterator[str]:
    """Return every file that a film names, however deep it stands."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name in PATH_FIELDS and isinstance(item, str):
                yield item
            else:
                yield from _named_files(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _named_files(item)


def _read_film(project: Path, found: _Film) -> None:
    """Fill in what the film file says. The parts found before a problem stay."""
    path = settings.engine_file(project)
    if path is None:
        return
    animated = path.name == "motion.json"
    found.engine = "animated" if animated else "text"
    if animated:
        page = motion.load_spec(path)
        found.length_s, content = page.duration, asdict(page)
    else:
        text = film.load_spec(path)
        found.length_s, content = text.duration_s, asdict(text)
        found.engine = "text" if text.composition is None else "animated"
    files = {name: run_folder(project) / name for name in _named_files(content) if name}
    found.files = tuple(file for file in files.values() if file.is_file())
    if missing := [name for name, file in files.items() if not file.is_file()]:
        raise SpecError([f"{path.name}: missing file {name}" for name in missing])


def _newest(folder: str) -> float:
    """Return the time of the newest file in a folder. Hidden files, caches and links to folders do not count."""
    newest = 0.0
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.name.startswith(".") or entry.name in GENERATED_FOLDERS or entry.is_junction():
                continue
            with suppress(FileNotFoundError):
                if entry.is_dir(follow_symlinks=False):
                    newest = max(newest, _newest(entry.path))
                elif entry.is_file():
                    newest = max(newest, entry.stat().st_mtime)
    return newest


def _last_change(project: Path, files: Iterable[Path]) -> float:
    """Return the time of the newest source: files in the folders of the project, except ``out``, and named files."""
    with os.scandir(project) as entries:
        folders = [entry.path for entry in entries if entry.is_dir() and entry.name != "out" and entry.name[0] != "."]
    return max([*map(_newest, folders), *(file.stat().st_mtime for file in files)], default=0.0)


def _film_file(project: Path) -> Path | None:
    path = project / "out" / f"{project.name}.mp4"
    return path if path.is_file() else None


def _last_render(film_file: Path | None, logged: _Entry | None) -> _Entry | None:
    """Prefer the log, which knows when a render started. A film can be newer, for example after the log is deleted."""
    if film_file is None:
        return logged
    made = film_file.stat().st_mtime
    if logged is not None and made < logged.at.timestamp() + LOG_PRECISION_S:
        return logged
    return _Entry("finished", datetime.fromtimestamp(made, UTC), made)


def _read_project(project: Path, history: _History) -> Project:
    problems: list[str] = []
    platform, facts, change, render = None, _Film(), 0.0, None
    folder, film_file = _key(path_from_run_folder(project)), _film_file(project)
    with _noted(problems):
        platform = _platform(project)
    with _noted(problems):
        _read_film(project, facts)
    with _noted(problems):
        change = _last_change(project, facts.files)
        render = _last_render(film_file, history.get(("render", folder)))
    check = history.get(("check", folder))
    more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
    return Project(
        name=project.name,
        folder=project.as_posix(),
        engine=facts.engine,
        length_s=facts.length_s,
        platform=platform,
        film=film_file.as_posix() if film_file else None,
        render=render.seen_after(change) if render else None,
        check=check.seen_after(change) if check else None,
        problem=f"{problems[0]}{more}" if problems else None,
    )


def _is_project(folder: Path) -> bool:
    """Recognize a project by ``data`` or ``brief.md``, so that shared assets in the same place are left out."""
    if folder.name.startswith(".") or not folder.is_dir():
        return False
    return (folder / "data").is_dir() or (folder / "brief.md").is_file()


def read_projects(homes: Iterable[Path]) -> list[Project]:
    """Read every project in the given folders and the event log of the current folder, once."""
    folders = [folder for home in homes if home.is_dir() for folder in home.iterdir() if _is_project(folder)]
    if not folders:
        return []
    history = _history(EventLog(Path.cwd() / workspace.EVENTS).read())
    return [_read_project(folder, history) for folder in folders]


def _by_date(project: Project) -> tuple[bool, float]:
    return project.render is None, -project.render.at.timestamp() if project.render else 0


def _by_length(project: Project) -> tuple[bool, float]:
    return project.length_s is None, project.length_s or 0


ORDERS: dict[str, Callable[[Project], Any]] = {
    "name": lambda project: (project.name.casefold(), project.folder),
    "date": _by_date,
    "length": _by_length,
    "status": lambda project: STATUSES.index(project.status),
}


def ordered(projects: Iterable[Project], order: str) -> list[Project]:
    """Sort the projects: names from A to Z, the newest render, the shortest film or the worst status first."""
    return sorted(sorted(projects, key=ORDERS["name"]), key=ORDERS[order])
