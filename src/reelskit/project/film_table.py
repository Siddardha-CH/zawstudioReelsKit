"""Reads a table with one film in each row. Its columns hold the values for the parameters of the film."""

from __future__ import annotations

import csv
import io
import ntpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from reelskit.project import params
from reelskit.project.params import BOOLEAN, INTEGER, MAX_NAME_LENGTH, NUMBER, Entry, Given, Param, quoted
from reelskit.schema import SpecError

NAME_COLUMN = "file"
FILM_TYPE = ".mp4"
SEPARATORS = ",;\t"
HEADER = 1
_DECIMAL_COMMA = {
    ";": re.compile(r"(-?[0-9]+),([0-9]+)"),
    "\t": re.compile(r"(-?[0-9]+),([0-9]{1,2}|[0-9]{4,})"),
}
_POLISH_BOOLEANS = {"prawda": "true", "fałsz": "false"}
_SEPARATOR_LINE = re.compile(rf'"?sep=([{SEPARATORS}])"?', re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Row:
    """The cells of one film by the names of their columns. ``number`` is the one that a spreadsheet shows."""

    number: int
    cells: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Table:
    """The rows that can be read. ``problems`` has the number and the problem of the others.

    So they are reported together with wrong values.
    """

    path: Path
    separator: str
    columns: tuple[str, ...]
    rows: tuple[Row, ...]
    problems: tuple[tuple[int, str], ...]

    def place(self, row: int, column: str | None = None) -> str:
        return _place(self.path, row, column)

    def name_column(self, wanted: str | None, rules: Mapping[str, Param]) -> str | None:
        """Return the column that names the films, or None when the values have to name them.

        A film can have a parameter ``file`` too. Its column names the films only when the user asks for it.
        """
        if wanted is None:
            return NAME_COLUMN if NAME_COLUMN in self.columns and NAME_COLUMN not in rules else None
        if wanted not in self.columns:
            known = ", ".join(self.columns)
            raise SpecError([f"{self.path.name}: there is no column {quoted(wanted)}, use one of: {known}"])
        return wanted

    def unknown_columns(self, rules: Mapping[str, Param], name_column: str | None) -> list[tuple[int, str]]:
        known = {*rules, name_column}
        wrong = [column for column in self.columns if column not in known]
        return [(HEADER, f"{self.place(HEADER, column)}: {params.unknown(column, rules)}") for column in wrong]

    def given(self, row: Row, rules: Mapping[str, Param]) -> Given:
        """Return the values of one film."""
        return {
            name: Entry(self.place(row.number, name), self._written(cell, rules[name]), written=True)
            for name, cell in row.cells.items()
            if name in rules
        }

    def film_name(self, row: Row, column: str) -> str:
        """Turn a cell into the name of a film that every system can save, without its ending."""
        cell = row.cells[column]
        name = params.file_part(cell.lower().removesuffix(FILM_TYPE))[:MAX_NAME_LENGTH].rstrip(".-")
        place = self.place(row.number, column)
        if not name:
            raise SpecError([f"{place}: must have a letter or digit for the name of a film, not {quoted(cell)}"])
        if ntpath.isreserved(name + FILM_TYPE):
            raise SpecError([f"{place}: {quoted(cell)} cannot be the name of a film, Windows keeps it for a device"])
        return name

    def decimal(self, number: float) -> str:
        """Write a number for the program that saved this table. It reads 3.5 as a date where a comma is usual."""
        return f"{number:g}".replace(".", "," if self.separator == ";" else ".")

    def _written(self, cell: str, rule: Param) -> str:
        """Read 49,90 as 49.90 and PRAWDA as true, as spreadsheets write them in some languages.

        A comma between cells can also be in a number, and between tabs 1,234 can mean 1234, so both stay an error.
        """
        if rule.type == BOOLEAN:
            return _POLISH_BOOLEANS.get(cell.lower(), cell)
        has_comma = self.separator in _DECIMAL_COMMA and rule.type in (NUMBER, INTEGER)
        number = _DECIMAL_COMMA[self.separator].fullmatch(cell) if has_comma else None
        return f"{number[1]}.{number[2]}" if number else cell


def _place(path: Path, row: int, column: str | None = None) -> str:
    where = f"{path.name}, row {row}"
    return where if column is None else params.place(f"{where}, column", column)


def _separated(text: str) -> tuple[str, str]:
    """Return the separator and the rows. A first line such as ``sep=;`` only names it, and Excel hides it."""
    first, _, rest = text.partition("\n")
    if named := _SEPARATOR_LINE.fullmatch(first.rstrip("\r")):
        return named[1], rest
    return max(SEPARATORS, key=first.count), text


def _records(path: Path) -> tuple[str, list[list[str]]]:
    """Return the separator and the cells of every row. An open quotation mark would hide rows."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        advice = "save it again as CSV with the UTF-8 encoding"
        raise SpecError([f"{path.name}: is not saved as UTF-8, {advice}"]) from None
    separator, rows = _separated(text)
    reader = csv.reader(io.StringIO(rows), delimiter=separator, strict=True)
    try:
        return separator, [[cell.strip() for cell in cells] for cells in reader]
    except csv.Error as error:
        line = reader.line_num + text.count("\n") - rows.count("\n")
        raise SpecError([f"{path.name}: line {line}: wrong quotation marks, {error}"]) from None


def _without_empty_end(cells: Sequence[str]) -> list[str]:
    """Drop the empty cells that a spreadsheet writes for columns which were used once."""
    length = max((index for index, cell in enumerate(cells, 1) if cell), default=0)
    return list(cells[:length])


def _header(path: Path, cells: Sequence[str]) -> list[str]:
    columns = _without_empty_end(cells)
    if not columns:
        raise SpecError([f"{_place(path, HEADER)}: names no columns, write the names of the parameters there"])
    problems = [f"{_place(path, HEADER)}: column {at} has no name" for at, name in enumerate(columns, 1) if not name]
    twice = [name for name in dict.fromkeys(columns) if name and columns.count(name) > 1]
    problems += [f"{_place(path, HEADER, name)}: is there more than once" for name in twice]
    if problems:
        raise SpecError(problems)
    return columns


def _cell_problem(cells: Sequence[str], columns: Sequence[str]) -> str | None:
    """Compare the number of cells with the columns. Empty cells after the last column do not count."""
    count = max(len(_without_empty_end(cells)), min(len(cells), len(columns)))
    if count == len(columns):
        return None
    advice = ". Write a text that holds the separator in quotation marks" if count > len(columns) else ""
    return f"needs {len(columns)} cells like row {HEADER}, not {count}{advice}"


def read(path: Path) -> Table:
    """Read a CSV file from any spreadsheet. Empty rows do not count, but the rows below them keep their numbers."""
    separator, records = _records(path)
    columns = _header(path, records[0] if records else ())
    used = [(number, cells) for number, cells in enumerate(records, 1) if number > HEADER and any(cells)]
    if not used:
        raise SpecError([f"{path.name}: has no rows below the names of the columns"])
    rows: list[Row] = []
    problems: list[tuple[int, str]] = []
    for number, cells in used:
        if problem := _cell_problem(cells, columns):
            problems.append((number, f"{_place(path, number)}: {problem}"))
        else:
            rows.append(Row(number, dict(zip(columns, cells, strict=False))))
    return Table(path, separator, tuple(columns), tuple(rows), tuple(problems))
