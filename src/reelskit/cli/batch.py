from __future__ import annotations

import argparse
import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from reelskit.cli import batch_plan, console, render
from reelskit.cli.arguments import Commands
from reelskit.cli.batch_plan import PlannedFilm, Source
from reelskit.delivery.output import replacing
from reelskit.delivery.runner import require_ffmpeg
from reelskit.film import spec as film
from reelskit.film.providers import require_provider
from reelskit.project import film_table, finished_films
from reelskit.project.film_table import NAME_COLUMN, Table
from reelskit.project.finished_films import Finished
from reelskit.project.params import NOTHING, Chosen
from reelskit.project.results import claim_results
from reelskit.project.versions import measure
from reelskit.schema import SpecError
from reelskit.standards import MAX_UNCONFIRMED_FILMS

RESULTS_FILE = "results.csv"
NOT_RENDERED = "not rendered"
OLD_FILM = "the file is an older film"
REASON_LENGTH = 100
WHOLE_FILM = {
    **{"start": None, "end": None, "keep": False, "skip_loudness": False, "skip_picture_check": False},
    **{"values": None, "params": None, "chosen": Chosen()},
}


@dataclass(slots=True)
class Job:
    """What became of one film. ``film`` is None until the film exists as its row wants it."""

    planned: PlannedFilm
    film: Finished | None = None
    state: str = NOT_RENDERED
    details: Mapping[str, object] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        return self.film is not None and self.film.passed

    @property
    def length_s(self) -> float | None:
        return self.film.length_s if self.film else None

    @property
    def result(self) -> str:
        """Tell what happened. The film of an earlier run stays, so nobody may take it for the new one."""
        is_old = self.film is None and self.planned.out.is_file()
        return f"{self.state} ({OLD_FILM})" if is_old else self.state

    def finish(self, how: str, film: Finished) -> None:
        self.film = film
        self.state = how if film.passed else f"{how}, but a check failed"

    def fail(self, error: Exception) -> None:
        """Keep the start of the message. The whole one can have many lines, and it was already printed."""
        reason = str(error).partition("\n")[0]
        self.state = f"failed: {reason[:REASON_LENGTH]}{'...' if len(reason) > REASON_LENGTH else ''}"


def _values(job: Job) -> dict[str, object]:
    """Return what ``--json`` tells about one film."""
    return {
        "row": job.planned.row,
        "film": job.planned.out,
        "params": job.planned.values,
        "length_s": job.length_s,
        "ready": job.ready,
        "result": job.result,
        "details": job.details,
    }


def _show(jobs: Sequence[Job]) -> None:
    rows = [
        (
            str(job.planned.row),
            job.planned.out.name,
            "" if job.length_s is None else f"{job.length_s:.1f} s",
            job.result,
        )
        for job in jobs
    ]
    table = console.table(("Row", "File", "Length", "Result"), rows)
    console.show(f"\n{table}", films=[_values(job) for job in jobs])


def _save(jobs: Sequence[Job], table: Table, file: Path) -> None:
    """Save the results for the program that saved the table, with its separator and its way to write numbers."""
    with replacing(file) as unfinished, unfinished.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=table.separator)
        writer.writerow(("row", "file", "length_s", "result"))
        for job in jobs:
            length = "" if job.length_s is None else table.decimal(job.length_s)
            writer.writerow((job.planned.row, job.planned.out.name, length, job.result))


def _is_wanted(count: int, skip_question: bool) -> bool:
    """Ask before many films, because they can take hours."""
    if count <= MAX_UNCONFIRMED_FILMS or skip_question:
        return True
    if console.confirmed(f"Render {count} films? This can take hours.", "nothing was rendered"):
        return True
    console.show("Nothing was rendered.")
    return False


class Batch:
    """Renders the films of a table one after another and remembers the finished ones."""

    def __init__(self, source: Source, table: Table, films: Sequence[PlannedFilm]) -> None:
        self.source = source
        self.table = table
        self.folder = batch_plan.folder(source.args)
        finished_films.refuse_other_table(self.folder, table.path)
        self.record = finished_films.load(self.folder)
        self.jobs = [Job(planned) for planned in films]

    def find_finished(self) -> list[Job]:
        """Mark the films that would not change, and return the others."""
        files = self.source.files()
        for job in self.jobs:
            out = job.planned.out
            film = self.record.get(out.name)
            if film and finished_films.is_current(out, film, self.source.made_from(job.planned, files)):
                job.finish("not changed", film)
        return [job for job in self.jobs if job.film is None]

    def _render(self, job: Job) -> Finished:
        """Render a film. Its sources are read before, so a change during the render makes it outdated."""
        planned = job.planned
        sources = self.source.made_from(planned, self.source.files())
        choices = vars(self.source.args) | WHOLE_FILM | {"out": planned.out, "given": planned.given}
        with console.part() as job.details:
            code = render.run(argparse.Namespace(**choices))
        facts = measure(planned.out, with_loudness=False)
        return Finished(sources, facts.sha256, facts.length_s, passed=code == 0)

    def _finish(self, job: Job) -> None:
        """Render a film and keep the result. A failure never stops the films after it."""
        try:
            film = self.record[job.planned.out.name] = self._render(job)
            finished_films.save(self.folder, self.table.path, self.record)
            job.finish("rendered", film)
        except (RuntimeError, ValueError, OSError) as error:
            console.error(error)
            job.fail(error)

    def _show_and_save(self, file: Path) -> None:
        _show(self.jobs)
        try:
            _save(self.jobs, self.table, file)
            console.success(f"saved the results: {file}")
        except OSError as error:
            console.warning(f"the results were not saved: {error}")

    def run(self, waiting: Sequence[Job]) -> None:
        """Render the films. The results are saved first too, so a file that cannot be replaced is known at once.

        Another table can take the folder while the question waits for an answer, so the owner is checked again.
        """
        claim_results(self.source.args.project_dir)
        file = self.folder / RESULTS_FILE
        finished_films.refuse_other_table(self.folder, self.table.path)
        _save(self.jobs, self.table, file)
        finished_films.save(self.folder, self.table.path, self.record)
        try:
            for number, job in enumerate(waiting, 1):
                console.show(f"\nFilm {number} of {len(waiting)}: row {job.planned.row}, {job.planned.out.name}")
                self._finish(job)
        finally:
            self._show_and_save(file)

    def report(self) -> int:
        others = [str(job.planned.row) for job in self.jobs if not job.ready]
        text = f"{len(self.jobs) - len(others)} of {len(self.jobs)} films are ready in {self.folder}"
        if others:
            console.failure(f"{text}, look at row {', '.join(others)}")
            return 1
        console.success(text)
        return 0


def _require_programs(source: Source) -> None:
    spec = source.spec(NOTHING)
    if isinstance(spec, film.FilmSpec):
        require_provider(spec.provider)
    require_ffmpeg()


def _batch(args: argparse.Namespace) -> int:
    if not args.table.is_file():
        raise FileNotFoundError(f"the file does not exist: {args.table}")
    source, table = batch_plan.load(args), film_table.read(args.table)
    try:
        batch = Batch(source, table, batch_plan.plan(source, table))
    except SpecError as error:
        console.report(error.problems, "")
        return 2
    waiting = batch.find_finished()
    count = len(batch.jobs)
    console.show(f"{args.table.name}: {count - len(waiting)} of {count} films are finished and did not change")
    if waiting:
        _require_programs(source)
    if not _is_wanted(len(waiting), args.yes):
        return 0
    batch.run(waiting)
    return batch.report()


def register(commands: Commands) -> None:
    batch = commands.add_parser("batch", help="render one film for each row of a CSV file")
    batch.add_argument("project_dir", type=Path)
    batch.add_argument("table", type=Path, help="CSV file, its columns have the names of the film parameters")
    batch.add_argument("--name", metavar="COLUMN", help=f"column with the names of the films (default: {NAME_COLUMN})")
    render.add_settings(batch)
    batch.add_argument("--yes", action="store_true", help=f"render more than {MAX_UNCONFIRMED_FILMS} films at once")
    batch.set_defaults(handler=_batch)
