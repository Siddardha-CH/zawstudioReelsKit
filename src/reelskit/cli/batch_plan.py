"""Checks every row of a table before ``reels batch`` renders the first film."""

from __future__ import annotations

import argparse
import ntpath
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from operator import itemgetter
from pathlib import Path

from reelskit import __version__
from reelskit.cli import checks, params, ratio, render
from reelskit.delivery.freshness import inputs
from reelskit.delivery.settings import Choice, Settings, resolve
from reelskit.film import spec as film
from reelskit.motion import spec as motion
from reelskit.project import finished_films
from reelskit.project import params as film_params
from reelskit.project.film_table import FILM_TYPE, Row, Table
from reelskit.project.params import NOTHING, Chosen, Given, Param, Value
from reelskit.project.results import project_name, results_folder
from reelskit.project.used_assets import named_files
from reelskit.schema import SpecError, read_object

USUAL_FOLDER = "films"


@dataclass(frozen=True, slots=True)
class PlannedFilm:
    """One row of the table without any problem."""

    row: int
    out: Path
    given: Given
    values: Mapping[str, Value]


@dataclass(frozen=True, slots=True)
class Source:
    """The film of a project, with the options of the command and the rules of its parameters."""

    args: argparse.Namespace
    path: Path
    settings: Settings
    rules: Mapping[str, Param]

    def spec(self, given: Given) -> motion.MotionSpec | film.FilmSpec:
        """Load the film as the render does."""
        if self.path.name == "motion.json":
            return render.load_motion(self.args, self.path, self.settings, given)
        spec = film.load_spec(self.path, self.settings.ratio, given, platform=self.settings.platform)
        return replace(spec, fps=self.settings.fps, provider=self.args.provider or spec.provider)

    def problems(self, given: Given) -> list[str]:
        try:
            return checks.film_problems(self.spec(given))
        except SpecError as error:
            return error.problems

    def files(self) -> dict[str, str]:
        """Return the sums of the files that all films use. The table only holds the values, so it does not count."""
        root, table = Path.cwd(), self.args.table.resolve()
        used = [file for file in inputs(self.args.project_dir, root) if file.resolve() != table]
        return finished_films.sums(used, root)

    def made_from(self, planned: PlannedFilm, files: Mapping[str, str]) -> str:
        """Return a sum of everything that decides about a film, also of a photo that only one of its values names."""
        root = Path.cwd()
        page = read_object(self.path).get("page")
        texts = [value for value in planned.values.values() if isinstance(value, str)]
        named = named_files(texts, self.path, root / page if isinstance(page, str) else self.path, root)
        sums = {**files, **finished_films.sums(named, root)}
        return finished_films.made_from(__version__, self._choices(), dict(planned.values), sums)

    def _choices(self) -> list[object]:
        """Return the settings that decide about every film, with the samples that an option of the command changes."""
        chosen, spec = self.settings, self.spec(NOTHING)
        samples = spec.samples if isinstance(spec, motion.MotionSpec) else None
        size, provider = asdict(chosen.size), self.args.provider
        return [chosen.fps, size, chosen.quality.name, samples, chosen.platform.name, provider]


def load(args: argparse.Namespace) -> Source:
    path = checks.require_engine_file(args.project_dir)
    render.refuse_options_without_effect(args, path)
    _require_folder(args)
    settings = resolve(args.project_dir, Choice(args.fps, args.size, args.quality, args.ratio))
    return Source(args, path, settings, film_params.describe(read_object(path), path.name))


def folder(args: argparse.Namespace) -> Path:
    """Return the folder for the films of a table. Two tables or two shapes of the same films do not mix."""
    name = film_params.file_part(args.table.stem) or USUAL_FOLDER
    return results_folder(args.project_dir) / ratio.named(args.project_dir, name, ratio.chosen(args))


def _require_folder(args: argparse.Namespace) -> None:
    """Refuse a table whose name no folder can have, because the system explains it only with a number."""
    wanted = folder(args)
    if ntpath.isreserved(wanted.name):
        reason = f"Windows keeps the name {wanted.name} for a device"
    elif wanted.exists() and not wanted.is_dir():
        reason = f"{wanted} is a file"
    else:
        return
    raise ValueError(f"the films need a folder with the name of the table: {reason}. Rename {args.table.name}")


def _require_parameters(source: Source, table: Table) -> None:
    """Refuse a film that no table can change, and one that is wrong without any values of the table."""
    if not source.rules:
        advice = f"describe the columns of the table in its {film_params.FIELD} first"
        raise SpecError([f"{table.path.name}: {source.path.name} has no parameters, {advice}"])
    if problems := source.problems(NOTHING):
        raise SpecError(problems)


class _Plan:
    """Collects the films and every problem, so that all errors of a table are known before the first render."""

    def __init__(self, source: Source, table: Table) -> None:
        self.source = source
        self.table = table
        self.column = table.name_column(source.args.name, source.rules)
        self.films: list[PlannedFilm] = []
        self.found = [*table.problems, *table.unknown_columns(source.rules, self.column)]
        self._first: dict[str, int] = {}

    def add(self, row: Row) -> None:
        """Check one row. A wrong value and a wrong name are both reported."""
        given = self.table.given(row, self.source.rules)
        chosen = self._reported(row, lambda: self._chosen(row, given))
        name = self._reported(row, lambda: self._name(row, chosen))
        if chosen is not None and name is not None:
            out = folder(self.source.args) / f"{name}{FILM_TYPE}"
            self.films.append(PlannedFilm(row.number, out, given, chosen.values))

    def _reported[T](self, row: Row, check: Callable[[], T]) -> T | None:
        try:
            return check()
        except SpecError as error:
            self.found += [(row.number, problem) for problem in error.problems]
            return None

    def _chosen(self, row: Row, given: Given) -> Chosen:
        """Check the film with these values. Problems of the film get the number of the row too."""
        path = self.source.path
        chosen = film_params.choose(read_object(path), path.name, given)
        if problems := self.source.problems(given):
            raise SpecError([f"{self.table.place(row.number)}: {problem}" for problem in problems])
        return chosen

    def _name(self, row: Row, chosen: Chosen | None) -> str | None:
        """Name a film after its cell, or after its values as ``reels render`` does. No other row may have this name."""
        if self.column is not None:
            name = self.table.film_name(row, self.column)
        elif chosen is not None:
            name = params.named(project_name(self.source.args.project_dir), chosen)
        else:
            return None
        above = self._first.setdefault(name.lower(), row.number)
        if above != row.number:
            same = "has the same values as" if self.column is None else "names the same film as"
            raise SpecError([f"{self.table.place(row.number, self.column)}: {same} row {above}"])
        return name


def plan(source: Source, table: Table) -> list[PlannedFilm]:
    """Return a film for every row, or report the problems of all rows together."""
    _require_parameters(source, table)
    result = _Plan(source, table)
    for row in table.rows:
        result.add(row)
    if result.found:
        raise SpecError([problem for _, problem in sorted(result.found, key=itemgetter(0))])
    return result.films
