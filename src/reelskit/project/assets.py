from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Container, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from itertools import chain, count
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from reelskit.delivery.loop_preview import is_loop_preview
from reelskit.schema import SpecError, read_object

KINDS = frozenset({"animation", "brand", "font", "music", "photo", "video", "copy"})
LICENSE_REQUIRED = frozenset({"animation", "font", "music", "photo", "video"})
FOLDERS = {"animation": "animations", "font": "fonts", "photo": "photos"}
MANIFEST_NAME = "manifest.json"
IGNORED_FILES = frozenset({"thumbs.db", "desktop.ini", "theme.json"})
FILE_TYPES = {
    ("animations",): frozenset({".lottie"}),
    ("fonts",): frozenset({".otf", ".ttf", ".woff", ".woff2"}),
    ("music",): frozenset({".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}),
    ("photos", "brand"): frozenset({".avif", ".gif", ".heic", ".jpeg", ".jpg", ".png", ".svg", ".webp"}),
    ("video",): frozenset({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}),
}
REQUIRED_FIELDS = ("id", "kind", "path", "sha256")


def _is_ignored_file(path: Path, folder: Path) -> bool:
    hidden = any(part.startswith(".") for part in path.relative_to(folder).parts)
    return hidden or path.name.lower() in IGNORED_FILES or is_loop_preview(path)


@dataclass(frozen=True, slots=True)
class AssetRecord:
    """One entry of the manifest. ``extra`` keeps the fields that a person added, such as ``author``."""

    id: str
    kind: str
    path: str
    sha256: str
    license: str = ""
    source: str = ""
    tags: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict, hash=False)

    @property
    def notes(self) -> dict[str, str]:
        """Return the fields that a person filled in by hand."""
        values = {"license": self.license.strip(), "source": self.source.strip(), "tags": ", ".join(self.tags)}
        return {name: value for name, value in values.items() if value}

    @classmethod
    def from_dict(cls, data: object, where: str = "manifest entry") -> AssetRecord:
        """Build a record or raise a SpecError that names the entry and every wrong field."""
        if not isinstance(data, dict):
            raise SpecError([f"{where} must be an object"])
        problems = [f"{where}: missing field {name}" for name in REQUIRED_FIELDS if name not in data]
        problems += [
            f"{where}: {name} must be text"
            for name in (*REQUIRED_FIELDS, "license", "source")
            if name in data and data[name] is None
        ]
        tags = data.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            problems.append(f"{where}: tags must be a list of text")
        if problems:
            raise SpecError(problems)
        return cls(
            id=str(data["id"]),
            kind=str(data["kind"]),
            path=str(data["path"]),
            sha256=str(data["sha256"]),
            license=str(data.get("license", "")),
            source=str(data.get("source", "")),
            tags=tuple(tags),
            extra={name: value for name, value in data.items() if name not in KNOWN_FIELDS},
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the entry as it is saved, with the extra fields at its end."""
        known = asdict(self) | {"tags": list(self.tags)}
        del known["extra"]
        return known | self.extra


KNOWN_FIELDS = frozenset(item.name for item in fields(AssetRecord)) - {"extra"}


class ScanResult(NamedTuple):
    """The new manifest entries and what happened to the old ones. ``records`` also holds the ``missing`` entries."""

    records: list[AssetRecord]
    moved: list[tuple[str, str]]
    missing: list[AssetRecord]
    removed: list[AssetRecord]


def safe_relative_path(value: str) -> PurePosixPath:
    """Reject absolute paths, drives and ``..``."""
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or any(part in {"..", ""} for part in path.parts) or ":" in value:
        raise ValueError(f"asset path is not allowed: {value}")
    return path


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def load_manifest(root: Path) -> list[AssetRecord]:
    path = root / MANIFEST_NAME
    if not path.exists():
        return []
    entries = read_object(path).get("assets", [])
    if not isinstance(entries, list):
        raise SpecError([f"{path.name}: assets must be a list"])
    records: list[AssetRecord] = []
    problems: list[str] = []
    for index, item in enumerate(entries, 1):
        try:
            records.append(AssetRecord.from_dict(item, f"{path.name}: assets item {index}"))
        except SpecError as error:
            problems += error.problems
    if problems:
        raise SpecError(problems)
    return records


def _composed(name: str) -> str:
    """Return one form of letters such as "ż". macOS can save them as a letter and a separate mark."""
    return unicodedata.normalize("NFC", name)


def find_record(root: Path, file: Path) -> tuple[Path, AssetRecord] | None:
    """Look the file up in the nearest manifest above it, but never outside the repository root."""
    root, file = root.resolve(), (root / file).resolve()
    for folder in file.parents:
        if folder.is_relative_to(root) and (folder / MANIFEST_NAME).is_file():
            path, manifest = _composed(file.relative_to(folder).as_posix()), folder.relative_to(root) / MANIFEST_NAME
            records = load_manifest(folder)
            return next(((manifest, record) for record in records if _composed(record.path) == path), None)
    return None


def has_license(root: Path, file: Path) -> bool:
    found = find_record(root, file)
    return found is not None and bool(found[1].license.strip())


def save_manifest(root: Path, records: list[AssetRecord]) -> None:
    """Replace the entries and keep every other field of the manifest."""
    path = root / MANIFEST_NAME
    kept = read_object(path) if path.exists() else {}
    payload = kept | {"version": 1, "assets": [record.to_dict() for record in records]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verify(root: Path, records: list[AssetRecord], require_files: bool = True) -> list[str]:
    """List manifest problems. Binaries stay local, so clean clones pass ``require_files=False``."""
    problems: list[str] = []
    seen: set[str] = set()
    for record in records:
        label = record.id
        if record.id in seen:
            problems.append(f"{label}: duplicate id")
        seen.add(record.id)
        if record.kind not in KINDS:
            problems.append(f"{label}: unknown kind '{record.kind}'")
        if record.kind in LICENSE_REQUIRED and not record.license.strip():
            problems.append(f"{label}: missing license (required for {record.kind})")
        try:
            relative = safe_relative_path(record.path)
        except ValueError as error:
            problems.append(f"{label}: {error}")
            continue
        file_path = root / Path(*relative.parts)
        if not file_path.is_file():
            if require_files:
                problems.append(f"{label}: missing file {record.path}")
            continue
        if sha256_file(file_path) != record.sha256:
            problems.append(f"{label}: SHA-256 does not match the manifest (was the file changed?)")
    return problems


def scanned_folders() -> tuple[str, ...]:
    return tuple(sorted(FOLDERS.get(kind, kind) for kind in KINDS))


def suggested_folders(path: Path) -> tuple[str, ...]:
    """Return the folders that fit the file type, or every folder for an unknown type."""
    suffix = path.suffix.lower()
    return next((folders for folders, suffixes in FILE_TYPES.items() if suffix in suffixes), scanned_folders())


def skipped(root: Path) -> list[Path]:
    """List the files that a scan does not read, relative to the root. System and hidden files are left out."""
    known = [path for name in (*scanned_folders(), MANIFEST_NAME) if (path := root / name).exists()]
    others = [entry for entry in sorted(root.iterdir()) if entry.exists() and not any(map(entry.samefile, known))]
    files = [path for entry in others for path in (sorted(entry.rglob("*")) if entry.is_dir() else [entry])]
    return [path.relative_to(root) for path in files if path.is_file() and not _is_ignored_file(path, root)]


def _files(root: Path) -> list[tuple[str, Path]]:
    folders = [(kind, root / FOLDERS.get(kind, kind)) for kind in sorted(KINDS)]
    return [
        (kind, path)
        for kind, folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file() and not _is_ignored_file(path, folder)
    ]


def _new_id(record: AssetRecord, taken: Container[str]) -> str:
    path = PurePosixPath(record.path)
    name = f"{record.kind}-{path.stem}".lower().replace(" ", "-")
    typed = f"{name}{path.suffix.lower().replace('.', '-')}"
    return next(option for option in chain((name, typed), (f"{typed}-{n}" for n in count(2))) if option not in taken)


def _with_unique_ids(records: Sequence[AssetRecord]) -> list[AssetRecord]:
    owners = {record.id: record for record in reversed(records) if record.id}
    result: list[AssetRecord] = []
    for record in records:
        if owners.get(record.id) is not record:
            record = replace(record, id=_new_id(record, owners))
            owners[record.id] = record
        result.append(record)
    return result


def _pair(files: Mapping[str, str], entries: Sequence[AssetRecord]) -> dict[str, AssetRecord]:
    """Give files their old entries. The content counts before the path, so a license stays with its own file."""
    known = {record.path: record for record in entries}
    pairs = {path: known[path] for path, sha in files.items() if path in known and known[path].sha256 == sha}
    waiting: dict[str, list[AssetRecord]] = {}
    for path, record in known.items():
        if path not in pairs:
            waiting.setdefault(record.sha256, []).append(record)
    for path, sha in files.items():
        if path not in pairs and (options := waiting.get(sha)):
            name = PurePosixPath(path).name
            pairs[path] = min(options, key=lambda record: PurePosixPath(record.path).name != name)
            options.remove(pairs[path])
    used = {record.path for record in pairs.values()}
    return {path: known[path] for path in files if path in known and path not in used} | pairs


def scan(root: Path) -> ScanResult:
    """Build records for files on disk. An entry follows its file, and one filled in by hand outlives a missing file."""
    entries = load_manifest(root)
    kinds = {path.relative_to(root).as_posix(): kind for kind, path in _files(root)}
    files = {path: sha256_file(root / path) for path in kinds}
    pairs = _pair(files, entries)
    records: list[AssetRecord] = []
    moved: list[tuple[str, str]] = []
    for path, sha in files.items():
        record = pairs.get(path, AssetRecord("", kinds[path], path, sha))
        if record.path != path:
            moved.append((record.path, path))
            record = replace(record, kind=kinds[path], path=path)
        records.append(replace(record, sha256=sha))
    used = set(pairs.values())
    lost = [record for record in entries if record not in used]
    missing = [record for record in lost if record.notes and record.path not in files]
    removed = [record for record in lost if record not in missing]
    return ScanResult(_with_unique_ids([*records, *missing]), moved, missing, removed)
