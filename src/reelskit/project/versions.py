"""Keeps finished films under their own numbers, each one next to a description of how it was made."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from reelskit.delivery.output import replacing
from reelskit.delivery.settings import read_json
from reelskit.delivery.video_input import video_input
from reelskit.project.assets import sha256_file
from reelskit.project.sources import Sources
from reelskit.schema import SpecError, build, read_object
from reelskit.sound import meter
from reelskit.sound.loudness import NoSoundTrackError

HOW_TO_KEEP = 'add --keep to `reels render` or "keep_versions": true to reel.json'
_NUMBERED = re.compile(r".+-v([0-9]{2,})", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RenderSettings:
    """What the film was rendered with. ``options`` are the ones given on the command line."""

    engine: str
    fps: int
    size: str
    width: int
    height: int
    quality: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FilmFacts:
    """What was measured in the finished file."""

    sha256: str
    bytes: int
    length_s: float | None = None
    loudness_lufs: float | None = None


@dataclass(frozen=True, slots=True)
class Description:
    """Content of the JSON file next to a version."""

    version: int
    rendered_at: str
    kit_version: str
    settings: RenderSettings
    film: FilmFacts
    sources: Sources
    note: str = ""

    def __post_init__(self) -> None:
        datetime.fromisoformat(self.rendered_at)


class SavedVersion(NamedTuple):
    film: Path
    details: Description

    @property
    def number(self) -> int:
        return self.details.version

    @property
    def is_missing(self) -> bool:
        return not self.film.is_file()

    @property
    def is_changed(self) -> bool:
        """Tell whether the file is no longer the film that the kit saved."""
        return self.film.is_file() and sha256_file(self.film) != self.details.film.sha256


def description_file(film: Path) -> Path:
    return film.with_suffix(".json")


def _number(file: Path) -> int | None:
    match = _NUMBERED.fullmatch(file.stem)
    return int(match[1]) if match else None


def _highest_number(folder: Path, name: str) -> int:
    """Look at every numbered file, because a renamed project has old names. A project itself can be ``film-v2024``."""
    files = (path for path in folder.iterdir() if path.suffix.lower() in {".mp4", ".json"} and path.stem != name)
    return max((number for file in files if (number := _number(file)) is not None), default=0)


@contextmanager
def next_version(folder: Path, name: str) -> Iterator[tuple[int, Path]]:
    """Yield a number that no other render can take and the file for its film. A failed render leaves no file.

    A render takes a number with a hidden folder, because only one of them can create it. A stop can come right after
    that, so the folder counts as the own one as soon as nobody else had it before.
    """
    folder.mkdir(parents=True, exist_ok=True)
    number = _highest_number(folder, name)
    while True:
        number += 1
        film = folder / f"{name}-v{number:02d}.mp4"
        claim = folder / f".version-{number}.claim"
        own = not claim.exists()
        try:
            try:
                claim.mkdir()
            except FileExistsError:
                own = False
            if own and _highest_number(folder, name) < number:
                try:
                    yield number, film
                except BaseException:
                    film.unlink(missing_ok=True)
                    raise
                return
        finally:
            if own:
                with suppress(OSError):
                    claim.rmdir()


def _length(film: Path) -> float | None:
    if shutil.which("ffprobe") is None:
        return None
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", *video_input(film)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    try:
        return round(float(result.stdout), 2)
    except ValueError:
        return None


def _loudness(film: Path) -> float | None:
    try:
        return round(meter.measure(film).integrated, 1)
    except NoSoundTrackError, meter.NoLoudnessError, RuntimeError:
        return None


def measure(film: Path, with_loudness: bool) -> FilmFacts:
    """Describe a finished film. A length or loudness that cannot be read stays empty, because the film is fine."""
    loudness = _loudness(film) if with_loudness else None
    return FilmFacts(sha256_file(film), film.stat().st_size, _length(film), loudness)


def link_or_copy(film: Path, target: Path) -> None:
    """Give a film a second name. A link needs no space on the disk, but not every file system has it."""
    try:
        os.link(film, target)
    except OSError:
        shutil.copyfile(film, target)


def keeps_versions(project: Path) -> bool:
    """Read ``keep_versions`` from ``reel.json``."""
    value = read_json(project / "data" / "reel.json").get("keep_versions", False)
    if not isinstance(value, bool):
        raise SpecError(["reel.json: keep_versions must be true or false"])
    return value


def refuse_kept_film(out: Path) -> None:
    """Protect a saved version from a render that names it as its output, also in other letters or through a link."""
    film = out.resolve()
    if _number(film) is not None and description_file(film).is_file():
        raise ValueError(f"{out} is a saved version, choose another --out")


def save(film: Path, details: Description) -> None:
    with replacing(description_file(film)) as file:
        file.write_text(json.dumps(asdict(details), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load(file: Path) -> SavedVersion:
    details = build(Description, read_object(file), file.name)
    if details.version != _number(file):
        raise SpecError([f"{file.name}: describes version {details.version}"])
    return SavedVersion(file.with_suffix(".mp4"), details)


def load(folder: Path) -> tuple[list[SavedVersion], list[str]]:
    """Return the versions in a folder, the oldest first, and the problems of the descriptions that cannot be read."""
    versions: list[SavedVersion] = []
    problems: list[str] = []
    for file in folder.glob("*.json"):
        if _number(file) is not None:
            try:
                versions.append(_load(file))
            except SpecError as error:
                problems += error.problems
            except OSError:
                problems.append(f"{file.name}: cannot be read, close the program that has it open")
    return sorted(versions, key=lambda version: version.number), problems


def find(versions: Sequence[SavedVersion], number: int | None = None) -> SavedVersion:
    """Return the version with a number, or the newest one."""
    if not versions:
        raise ValueError(f"there are no saved versions yet: {HOW_TO_KEEP}")
    wanted = versions[-1].number if number is None else number
    found = [version for version in versions if version.number == wanted]
    if len(found) > 1:
        names = ", ".join(version.film.name for version in found)
        raise ValueError(f"these films have the same number {wanted}: {names}. Move the ones of other projects away")
    if not found:
        numbers = ", ".join(str(version.number) for version in versions)
        raise ValueError(f"there is no version {wanted}, only: {numbers}")
    return found[0]


def add_note(version: SavedVersion, note: str) -> None:
    save(version.film, replace(version.details, note=" ".join(note.split())))


def remove(version: SavedVersion) -> None:
    """Delete the film first, so that a film that another program holds open keeps its description."""
    try:
        version.film.unlink(missing_ok=True)
    except PermissionError as error:
        raise PermissionError(f"cannot remove {version.film}: close the program that has it open") from error
    description_file(version.film).unlink()
