"""Searches film pages, scripts, scores and data files for the assets that they name.

A person deletes what looks unused, so every doubt counts as "maybe used".
"""

from __future__ import annotations

import re
import unicodedata
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from html import unescape
from pathlib import Path, PurePath, PurePosixPath
from posixpath import dirname, join, normpath
from typing import NamedTuple
from urllib.parse import unquote

from reelskit.project import workspace
from reelskit.project.assets import MANIFEST_NAME

PAGES = frozenset({".htm", ".html", ".xhtml"})
SCRIPTS = frozenset({".bat", ".cjs", ".cmd", ".js", ".mjs", ".ps1", ".py", ".sh"})
DATA = frozenset({".csv", ".json", ".toml", ".tsv", ".txt", ".xml", ".yaml", ".yml"})
ASSETS_WITH_PATHS = frozenset({".gltf", ".svg"})
SEARCHED_TYPES = PAGES | SCRIPTS | DATA | ASSETS_WITH_PATHS | {".css"}
QUOTES = "\"'`"
_ASSETS = workspace.ASSETS.as_posix()
_SLASHES = re.compile(r"[\\/]+")
_WORDS = re.compile(r"""[^\s"'`()<>=,;]+""")
_REMOTE = re.compile(r"""https?:/(?!localhost|127\.)[^\s"'`()<>,;|]*""", re.IGNORECASE)
_ESCAPED = re.compile(r"((?:\\u[0-9A-Fa-f]{4})+)|\\([^\w\r\n])")
_FROM_CODE = re.compile(r"\$?\{[^{}]*\}|%(?:\(\w+\))?\d*[ds]|\*+|\ufffd+")
_ADDED_BY_CODE = re.compile(r"""["'`]\s*\+.{1,80}?\+\s*["'`]|\$\{[^{}\n]*\}""")
_JOINED_BY_SLASH = re.compile(r"""(?:(["'])\s*)?/\s*[FRfr]{0,2}["']""")
_NEXT_PART = re.compile(r"""["'`]\s*[,/]\s*[FRfr]{0,2}["'`]""")
_JOINED_BY_CALL = re.compile(
    r"""\b(?:\w*Path|join|joinpath|resolve)\((?:(?:[^"'`;=)]|\)(?!\s*\n)){0,200}+["'`][^"'`\n]*+["'`])++"""
)
_SIDE_BY_SIDE = re.compile(r"""(?<=["'`])([^"'`\n]++)["'`]\s*[^\w\s"'`/;=:][^"'`;=:]{0,80}["'`](?=([^"'`\n]++)["'`])""")


class Source(NamedTuple):
    """A file to search, as a path from the root, and the project that it belongs to.

    A result, such as the record of an earlier version, names what an old film used, so it proves no use today.
    """

    path: str
    user: str
    is_result: bool = False


class Usage(NamedTuple):
    """Who names an asset. ``maybe`` holds those that name only its file or its folder, so code can build the path."""

    certain: set[str]
    maybe: set[str]


class _Index(NamedTuple):
    """The assets by path, by file name and by folder. A slash at the start of a folder means the root."""

    files: dict[str, list[str]]
    names: dict[str, list[str]]
    folders: dict[str, list[str]]
    folder_names: set[str]
    endings: set[str]


def is_searched(path: PurePath) -> bool:
    """Tell whether a file, as a path from the root, can name assets.

    The manifest and the license texts next to the assets describe them, so they prove no use.
    """
    if path.name == MANIFEST_NAME and path.parent.name == workspace.ASSETS.name:
        return False
    suffix = path.suffix.lower()
    return suffix in SEARCHED_TYPES and not (suffix == ".txt" and workspace.ASSETS.name in path.parts)


def _key(text: str) -> str:
    """Make names equal that Windows or macOS treat as equal. A film may move between systems."""
    return unicodedata.normalize("NFC", text).casefold()


def _last(path: str) -> str:
    return _key(path.rstrip("/").rpartition("/")[2])


def _ending(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:] if dot >= 0 else ""


def _folders(asset: str) -> Iterator[str]:
    """Return every folder that holds an asset, from the root and as each shorter path that code can add to another one.

    The folder of all assets is left out, because its name alone would make every asset look used.
    """
    parts = dirname(asset).split("/")
    first = parts.index(workspace.ASSETS.name) if workspace.ASSETS.name in parts else 0
    for end in range(first + 1, len(parts) + 1):
        folder = "/".join(parts[:end])
        if folder != _ASSETS or end == len(parts):
            yield f"/{folder}"
        if folder != _ASSETS:
            yield from ("/".join(parts[start:end]) for start in range(end) if start != first or end != first + 1)


def _index(assets: Iterable[str]) -> _Index:
    index = _Index(defaultdict(list), defaultdict(list), defaultdict(list), set(), set())
    for asset in assets:
        index.files[_key(asset)].append(asset)
        index.names[_last(asset)].append(asset)
        index.endings.add(_ending(_last(asset)))
        for folder in _folders(asset):
            index.folders[_key(folder)].append(asset)
            index.folder_names.add(_last(folder))
    return index


def _read(root: Path, path: str, problems: list[str]) -> str:
    content = (root / path).read_bytes()
    encoding = "utf-16" if content.startswith((BOM_UTF16_LE, BOM_UTF16_BE)) else "utf-8-sig"
    try:
        return content.decode(encoding)
    except UnicodeDecodeError:
        problems.append(f"{path} is not saved as UTF-8, so assets with special letters in their names can look unused")
        return content.decode(encoding, errors="replace")


def _without_escape(found: re.Match[str]) -> str:
    codes, sign = found.groups()
    return bytes.fromhex(codes.replace("\\u", "")).decode("utf-16-be", errors="replace") if codes else sign


def _one_path(call: re.Match[str]) -> str:
    """Join the quoted parts of a call. Code can stand before and between them, so each can have an unknown start."""
    return re.sub(r"""["'`]([^"'`\n]*)["'`]""", r'"{}/\1"', _NEXT_PART.sub("/", call[0]))


def _readings(content: str) -> set[str]:
    """Return a text as it is written, and as a browser or a script reads it: without escapes and with joined paths."""
    texts = {
        content,
        unescape(content),
        _ESCAPED.sub(_without_escape, content),
        _ADDED_BY_CODE.sub("{}", content),
        _JOINED_BY_SLASH.sub(lambda found: "/" if found[1] else " {}/", content),
        _JOINED_BY_CALL.sub(_one_path, content),
    }
    return {_REMOTE.sub(" ", _SLASHES.sub("/", text.replace("</", "<"))) for text in texts}


def _paths(texts: Iterable[str]) -> set[str]:
    """Return every part of a text that can be a path: between two quotes, or without quotes a single word."""
    parts = {part for text in texts for quote in QUOTES for part in text.split(quote) if "\n" not in part}
    parts.update(*(_WORDS.findall(text) for text in texts))
    parts.update([part.removeprefix("{}") for part in parts if part.startswith("{}/")])
    return {name for part in parts for name in (part, unquote(part), unquote(re.split("[?#]", part)[0]))}


def _names_inside(texts: Iterable[str], index: _Index) -> Iterator[str]:
    """Return the file names of assets that stand anywhere in a text, such as in ``src=logo.png&v=2``."""
    endings = "|".join(map(re.escape, filter(None, index.endings)))
    lengths = {len(name) for name in index.names}
    for text in map(_key, {*texts, *map(unquote, texts)} if endings else ()):
        for found in re.finditer(rf"(?:{endings})(?!\w)", text):
            for start in (found.end() - length for length in lengths if length <= found.end()):
                name = text[start : found.end()]
                if name in index.names and not re.match(r"[\w-]", text[start - 1 : start]):
                    yield name


def _places(path: str, homes: Iterable[str]) -> list[str]:
    """Return the paths from the root that a path can mean in a file. A leading slash is the root."""
    return [normpath(join("/", home, path)).lstrip("/") for home in homes]


def _in_folder(folder: str, homes: Iterable[str], index: _Index) -> list[str]:
    """Return the assets in a folder and below. Code can add the start of the path, so then its end is enough."""
    if _last(folder) not in index.folder_names:
        return []
    starts = {str(start) for home in homes for start in (PurePosixPath(home), *PurePosixPath(home).parents)}
    places = {_key(place) for place in _places(folder.lstrip("/"), starts)}
    if found := [asset for place in places for asset in index.folders.get(f"/{place}", ())]:
        return found
    parts = _key(normpath(join("/", folder))).strip("/").split("/")
    ends = ("/".join(parts[start:]) for start in range(len(parts)))
    return next((index.folders[end] for end in ends if end in index.folders), [])


def _in_named_folder(name: str, homes: Iterable[str], index: _Index) -> list[str]:
    """Return the assets that a path without its end can lead to: ``photos/``, ``photos/day-`` or ``photos/${name}``."""
    if "/" not in name:
        return []
    options = [
        option
        for piece in (re.split(r"\$?\{", part)[0] for part in _FROM_CODE.split(name))
        if "/" in piece
        for option in ((piece, ""), (piece.rpartition("/")[0], _key(piece.rpartition("/")[2])))
    ]
    return [
        asset
        for folder, beginning in options
        for asset in _in_folder(folder, homes, index)
        if f"/{beginning}" in "/" + _key(asset).partition(f"/{_last(folder)}/")[2]
    ]


def _in_folders_side_by_side(content: str, index: _Index) -> Iterator[str]:
    """Return the assets in a folder that is written next to its parent, such as ``"assets", "music"``."""
    for parent, name in _SIDE_BY_SIDE.findall(_SLASHES.sub("/", _JOINED_BY_CALL.sub(_one_path, content))):
        yield from index.folders.get(f"{_last(parent)}/{_key(name).strip('/')}", ())


def _has_letters(text: str) -> bool:
    return any(map(str.isalnum, text))


def _with_name_from_code(name: str, index: _Index) -> list[str]:
    """Return the assets whose path fits one that code completes: ``day-{number}.jpg``, ``*.jpg`` or ``a/{b}/{c}.jpg``.

    A name without a single fixed letter, such as ``{name}.jpg``, needs a folder, or else it fits every picture.
    """
    if "." not in name:
        return []
    path = _FROM_CODE.sub("{}", _key(name)).lstrip("./")
    folder, _, last = path.rpartition("/")
    fixed = last.replace("{}", "")
    ending = _ending(fixed)
    if "{}" not in last or ending not in {".", *index.endings}:
        return []
    if _has_letters(fixed.removesuffix(ending)):
        known, wanted = index.names, last
    elif _has_letters(folder) or "*" in name:
        known, wanted = index.files, path
    else:
        return []
    pattern = re.compile("(?:.*/)?" + ".*".join(map(re.escape, wanted.split("{}"))))
    return [asset for text, assets in known.items() if pattern.fullmatch(text) for asset in assets]


def _matches(name: str, homes: Iterable[str], index: _Index, root: Path) -> tuple[list[str], bool]:
    """Return the assets that a name leads to, and whether that is certain.

    A path to a file outside the assets says nothing about an asset with the same name.
    """
    if _last(name) not in index.names:
        return _in_named_folder(name, homes, index) or _with_name_from_code(name, index), False
    places = _places(name, homes)
    if exact := [asset for place in places for asset in index.files.get(_key(place), ())]:
        return exact, True
    same_name = index.names[_last(name)]
    if named := {(root / place).resolve() for place in places if (root / place).is_file()}:
        return [asset for asset in same_name if (root / asset).resolve() in named], True
    return same_name, False


def _used_in(content: str, homes: Iterable[str], index: _Index, root: Path) -> Usage:
    """Return the assets that a text names for certain and maybe."""
    used = Usage(set(), set())
    texts = _readings(content)
    paths = _paths(texts)
    for path in paths:
        found, is_certain = _matches(path, homes, index, root)
        (used.certain if is_certain else used.maybe).update(found)
    used.maybe.update(_in_folders_side_by_side(content, index))
    for name in set(_names_inside(texts, index)).difference(map(_last, paths)):
        used.maybe.update(index.names[name])
    return used


def _folders_of_pages(sources: Iterable[Source]) -> dict[str, set[str]]:
    """A script or data file is loaded by a page, so its paths can count from the folder of the page."""
    folders: defaultdict[str, set[str]] = defaultdict(set)
    for path, user, _ in sources:
        if Path(path).suffix.lower() in PAGES:
            folders[user].add(dirname(path))
    return folders


def find_usage(root: Path, sources: Sequence[Source], assets: Iterable[str], problems: list[str]) -> dict[str, Usage]:
    """Find who names each asset. A file that names itself, as drawing programs write it into an SVG, proves no use."""
    index = _index(assets)
    usage = {asset: Usage(set(), set()) for found in index.files.values() for asset in found}
    pages = _folders_of_pages(sources)
    for path, user, is_result in sources:
        try:
            content = _read(root, path, problems)
        except OSError as error:
            problems.append(f"cannot read {path} ({error.strerror}), so the assets that it uses can look unused")
            continue
        used = _used_in(content, {"", dirname(path), *pages.get(user, ())}, index, root)
        for asset in used.certain - {path}:
            (usage[asset].maybe if is_result else usage[asset].certain).add(user)
        for asset in used.maybe - {path}:
            usage[asset].maybe.add(user)
    return {asset: Usage(certain, maybe - certain) for asset, (certain, maybe) in usage.items()}
