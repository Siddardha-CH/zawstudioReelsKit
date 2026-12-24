from __future__ import annotations

import hashlib
import json
from collections.abc import Container
from dataclasses import asdict, dataclass, replace
from itertools import chain, count
from pathlib import Path, PurePosixPath

from reelskit.schema import SpecError, read_object

KINDS = frozenset({"brand", "font", "music", "photo", "video", "copy"})
LICENSE_REQUIRED = frozenset({"font", "music", "photo", "video"})
FOLDERS = {"font": "fonts", "photo": "photos"}
MANIFEST_NAME = "manifest.json"
IGNORED_FILES = frozenset({"thumbs.db", "desktop.ini"})
REQUIRED_FIELDS = ("id", "kind", "path", "sha256")


def _is_ignored_file(path: Path, folder: Path) -> bool:
    relative_parts = path.relative_to(folder).parts
    return any(part.startswith(".") for part in relative_parts) or path.name.lower() in IGNORED_FILES


@dataclass(frozen=True, slots=True)
class AssetRecord:
    id: str
    kind: str
    path: str
    sha256: str
    license: str = ""
    source: str = ""
    tags: tuple[str, ...] = ()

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
        )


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


def has_license(root: Path, file: Path) -> bool:
    """Look the file up in the nearest manifest above it, but never outside the repository root."""
    root, file = root.resolve(), (root / file).resolve()
    for folder in file.parents:
        if folder.is_relative_to(root) and (folder / MANIFEST_NAME).is_file():
            path = file.relative_to(folder).as_posix()
            return any(record.path == path and record.license.strip() for record in load_manifest(folder))
    return False


def save_manifest(root: Path, records: list[AssetRecord]) -> None:
    payload = {"version": 1, "assets": [asdict(record) | {"tags": list(record.tags)} for record in records]}
    (root / MANIFEST_NAME).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def _files(root: Path) -> list[tuple[str, Path]]:
    folders = [(kind, root / FOLDERS.get(kind, kind)) for kind in sorted(KINDS)]
    return [
        (kind, path)
        for kind, folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file() and not _is_ignored_file(path, folder)
    ]


def _new_id(kind: str, path: Path, taken: Container[str]) -> str:
    name = f"{kind}-{path.stem}".lower().replace(" ", "-")
    typed = f"{name}{path.suffix.lower().replace('.', '-')}"
    return next(option for option in chain((name, typed), (f"{typed}-{n}" for n in count(2))) if option not in taken)


def scan(root: Path) -> list[AssetRecord]:
    """Build records for files on disk, keeping the metadata and ids already in the manifest."""
    known = {record.path: record for record in load_manifest(root)}
    files = [(kind, path, path.relative_to(root).as_posix()) for kind, path in _files(root)]
    owners: dict[str, str] = {}
    for _, _, relative in files:
        if relative in known:
            owners.setdefault(known[relative].id, relative)
    records: list[AssetRecord] = []
    for kind, path, relative in files:
        record = known.get(relative, AssetRecord("", kind, relative, ""))
        if owners.get(record.id) != relative:
            record = replace(record, id=_new_id(kind, path, owners))
            owners[record.id] = relative
        records.append(replace(record, sha256=sha256_file(path)))
    return records
