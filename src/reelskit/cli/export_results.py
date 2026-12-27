"""What became of the files for every platform, as the table at the end of an export and as values for ``--json``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.export_plan import Target
from reelskit.project.versions import FilmFacts

FILM, CHECKS, LOUDNESS = "film", "checks", "loudness"
OLD_FILM = "the file is an older film"
HEADERS = ("Platform", "Length", "Size", "File", "Loudness", "Checks")


@dataclass(slots=True)
class Result:
    """The files of one platform. ``facts`` is None until its film exists, and ``made`` tells how it came to be."""

    target: Target
    made: str | None = None
    facts: FilmFacts | None = None
    loudness: float | None = None
    failed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files: dict[str, Path] = field(default_factory=dict)
    details: Mapping[str, object] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        return self.facts is not None and not self.failed

    def _loudness(self) -> str:
        """A film without sound has nothing to measure. A measurement that failed is one of the failed checks."""
        if self.loudness is not None:
            return f"{self.loudness:.1f} LUFS"
        return "not measured" if {CHECKS, LOUDNESS} & {*self.failed} else "no sound"

    @property
    def checks(self) -> str:
        """Tell the result in a few words, also that the film of an earlier export is still there."""
        if self.failed:
            is_old = self.facts is None and self.target.film.is_file()
            return f"failed: {', '.join(self.failed)}" + (f" ({OLD_FILM})" if is_old else "")
        count = len(self.warnings)
        return f"passed, {count} warning{'s' if count > 1 else ''}" if count else "passed"

    def row(self) -> tuple[str, ...]:
        size, facts = self.target.settings.size, self.facts
        length = f"{facts.length_s:.1f} s" if facts and facts.length_s is not None else ""
        file = f"{facts.bytes / 1e6:.1f} MB" if facts else ""
        loudness = self._loudness() if facts else ""
        return self.target.name, length, f"{size.width} x {size.height}", file, loudness, self.checks

    def values(self) -> dict[str, object]:
        size, facts = self.target.settings.size, self.facts
        return {
            "platform": self.target.name,
            "ready": self.ready,
            "result": self.checks,
            "made": self.made,
            "folder": self.target.folder,
            "film": self.target.film,
            "cover": self.files.get("cover"),
            "captions": self.files.get("captions"),
            "post_text": self.files.get("post text"),
            "width": size.width,
            "height": size.height,
            "length_s": facts and facts.length_s,
            "file_size_mb": facts and facts.bytes / 1e6,
            "loudness_lufs": self.loudness,
            "warnings": self.warnings,
            "details": self.details,
        }


def show(results: Sequence[Result]) -> None:
    table = console.table(HEADERS, [result.row() for result in results])
    console.show(f"\n{table}", exports=[result.values() for result in results])


def report(results: Sequence[Result], folder: Path) -> int:
    """Print the last line, which names the platforms that still need work, and return the exit code."""
    others = [result.target.name for result in results if not result.ready]
    text = f"{len(results) - len(others)} of {len(results)} platforms are ready in {folder}"
    if others:
        console.failure(f"{text}, look at {', '.join(others)}")
        return 1
    console.success(text)
    return 0
