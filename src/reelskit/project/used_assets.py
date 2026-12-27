"""Finds the files that a film uses by their names in its data and code."""

from __future__ import annotations

import ast
import json
import os
import re
from collections.abc import Iterable, Iterator
from contextlib import suppress
from html import unescape
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

from reelskit.project import theme
from reelskit.project.assets import FILE_TYPES, MANIFEST_NAME
from reelskit.project.cut_list import sources
from reelskit.project.lottie_files import is_lottie
from reelskit.project.workspace import THEME
from reelskit.schema import SCHEMA_FIELD, SpecError, read_object

MEDIA_TYPES = frozenset().union(*FILE_TYPES.values()) | {
    *(".3gp", ".ac3", ".aif", ".aiff", ".bmp", ".caf", ".exr", ".glb", ".gltf", ".hdr", ".heif", ".ico", ".jfif"),
    *(".mka", ".mp2", ".mpeg", ".mpg", ".oga", ".ogv", ".opus", ".tif", ".tiff", ".ttc", ".weba", ".wma", ".wmv"),
}
PAGES = frozenset({".htm", ".html"})
WEB_TYPES = PAGES | {".css", ".js", ".mjs"}
SPEC_TYPES = frozenset({".json", ".py"})
DRAWING = ".svg"
CODE_TYPES = WEB_TYPES | SPEC_TYPES | {DRAWING}
CODE_FIELDS = ("page", "score", "composition")
LONGEST_NAME = 1000
_COMMENT = re.compile(
    r"<!--.*?-->|(?:^|(?<=[\s;{},]))/\*.*?\*/|^\s*//(?![^\n]*<[a-zA-Z/])[^\n]*", re.DOTALL | re.MULTILINE
)
_LINE_END = re.compile(
    r"""(?P<text>(?<!\\)(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`))|(?<=[\s;,){}])//[^\n]*""",
    re.DOTALL,
)
_NAME_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r'(?<!\\)"((?:\\.|[^"\\\n])*)"',
        r"(?<!\w)'((?:\\.|[^'\\\n])*)'",
        r"`([^`]*)`",
        r"""\burl\(\s*([^"'\s)]+)""",
        r"""\b(?:href|poster|src)=([^"'\s>]+)""",
        r"""(?<![^"'\s,])([^"'\s,]++)(?=\s+[\d.]+[wx]\b|,\s+[^"'\s,]++\s+[\d.]+[wx]\b)""",
    )
)
_IN_A_DRAWING = re.compile(r"""\bhref\s*=\s*["']([^"']+)|\burl\(\s*["']?([^"')]+)""", re.IGNORECASE)
_BEFORE_A_NAME = ('"', "'", "`", "\n", "&quot;")
_ENDING = re.compile(
    rf"""\.(?:{"|".join(sorted(kind[1:] for kind in MEDIA_TYPES | WEB_TYPES | SPEC_TYPES))})"""
    r"""(?:[?#][^"'`&\\\n]*)?(?=\\?["'`]|&quot;)""",
    re.IGNORECASE,
)
_REMOTE = re.compile(r"(?:\w{2,}:)?[/\\]{2}")
_WITH_ENDING = re.compile(rf"[^\n]{{0,{LONGEST_NAME}}}\.\w{{1,10}}")


class UsedAssets(NamedTuple):
    """Files as paths from the root, or full paths outside of it, and pairs of a file and a name in it without a match.

    Such a name is an address on the internet, a part of a name that the code builds, or a missing file.
    """

    files: list[Path]
    unresolved: list[tuple[Path, str]]


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        items = value if isinstance(value, list) else [item for key, item in value.items() if key != SCHEMA_FIELD]
        for item in items:
            yield from _strings(item)


def _without_comment(found: re.Match[str]) -> str:
    """Drop a comment after code. With an odd quote or a tag it can also be a text on the screen, so it stays."""
    part = found[0]
    is_comment = not (found["text"] or "<" in part or any(part.count(quote) % 2 for quote in "\"'`"))
    return " " if is_comment else part


def _names(code: str) -> Iterator[str]:
    """Yield every text in quotes, and also what stands before a file ending with a quote after it.

    One odd quote, as in ``27"``, shifts all pairs after it, and a name between two pairs would be lost.
    """
    found = [match for pattern in _NAME_PATTERNS for match in pattern.finditer(code)]
    yield from (match[1] for match in found)
    ends = {match.end(1) for match in found}
    for ending in _ENDING.finditer(code):
        if ending.end() not in ends:
            name = code[max(0, ending.start() - LONGEST_NAME) : ending.end()]
            for quote in _BEFORE_A_NAME:
                name = name.rpartition(quote)[2]
            yield name


def _path(address: str) -> str:
    return unquote(re.split("[?#]", unescape(address))[0])


def _texts(source: Path, root: Path, look: theme.Theme) -> list[str]:
    """Return every text in a file that can name another file, and the files behind its names from the theme."""
    content = source.read_text(encoding="utf-8-sig", errors="replace")
    if source.suffix.lower() == DRAWING:
        return [_path(name or address) for name, address in _IN_A_DRAWING.findall(content)]
    if source.suffix.lower() in WEB_TYPES:
        code = _COMMENT.sub(" ", content)
        if source.suffix.lower() != ".css":
            code = _LINE_END.sub(_without_comment, code)
        return [*map(_path, _names(code)), *(f"/{file}" for file in look.page_files(code))]
    try:
        if source.suffix.lower() == ".json":
            data = json.loads(content)
            texts = list(_strings(data))
            return [*texts, *theme.film_files(data, root, look), *look.page_files("\n".join(texts))]
        constants = [node.value for node in ast.walk(ast.parse(content)) if isinstance(node, ast.Constant)]
        return [value for value in constants if isinstance(value, str)]
    except (SyntaxError, ValueError) as error:
        raise ValueError(f"cannot read {source.name}: {error}") from None


def _names_files(file: Path, root: Path) -> bool:
    """The manifest and the theme name files too, but a film uses only some of them."""
    return file.suffix.lower() in CODE_TYPES and file.name != MANIFEST_NAME and file != root / THEME


def _find(name: str, source: Path, page: Path, root: Path) -> Path | None:
    """Look for a file like the engine or the browser does, which reads the names in a data file from the page.

    A name in the local network is not opened, because that would connect.
    """
    if _REMOTE.match(name):
        return None
    folders = [source.parent, page.parent]
    folders.insert(0 if source.suffix.lower() in SPEC_TYPES else 2, root)
    places = [folder / name for folder in folders]
    if name.startswith("/"):
        places.insert(0, root / name.lstrip("/\\"))
    return next((path for path in map(Path, map(os.path.abspath, places)) if path.is_file()), None)


def _links(texts: Iterable[str], source: Path, page: Path, root: Path) -> Iterator[tuple[str, Path | None]]:
    """Pair every text that names a media or code file with this file. Only a media file can be missing."""
    for name in dict.fromkeys(texts):
        _, dot, ending = name.rpartition(".")
        kind = dot + ending.lower()
        if kind in MEDIA_TYPES:
            yield name, _find(name, source, page, root)
        elif kind in WEB_TYPES | SPEC_TYPES and (file := _find(name, source, page, root)):
            yield name, file


def _from_root(file: Path, root: Path) -> Path:
    return file.relative_to(root) if file.is_relative_to(root) else file


def _film_strings(film: Path, root: Path) -> Iterator[str]:
    """Return the texts of the film file. Without its page an animated film would look like one that uses no files."""
    fields = read_object(film)
    for name in map(fields.get, CODE_FIELDS):
        if isinstance(name, str) and _find(name, film, film, root) is None:
            raise FileNotFoundError(
                f"{film.name}: missing file {name}. Run the command in the folder where this path starts"
            )
    return _strings(theme.apply(fields, root))


def used_assets(film: Path, root: Path) -> UsedAssets:
    """Follow ``film.json`` or ``motion.json`` to its page, styles, scripts, data and score, and list their media.

    The clip of a cut list stands for the recordings in the list, whose licenses count.
    """
    root, film = root.resolve(), film.resolve()
    look = theme.load(root)
    waiting: list[tuple[Path, Path, Iterable[str]]] = [(film, film, _film_strings(film, root))]
    seen = {film}
    files: dict[Path, None] = {}
    unresolved: list[tuple[Path, str]] = []
    while waiting:
        source, page, texts = waiting.pop(0)
        for name, link in _links(texts, source, page, root):
            if link is None:
                unresolved.append((_from_root(source, root), name))
                continue
            file = link.resolve()
            if is_lottie(file):
                files[file] = None
                continue
            kind = file.suffix.lower()
            if kind in MEDIA_TYPES:
                files |= dict.fromkeys(recording.resolve() for recording in sources(file))
            if file not in seen and _names_files(file, root):
                seen.add(file)
                waiting.append((file, file if kind in PAGES else page, _texts(file, root, look)))
    return UsedAssets([_from_root(file, root) for file in files], unresolved)


def named_files(texts: Iterable[str], film: Path, page: Path, root: Path) -> set[Path]:
    """Return the files that texts name, found from the places where the names in a film file start."""
    names = {name for name in texts if _WITH_ENDING.fullmatch(name)}
    return {file for name in names if (file := _find(name, film, page, root))}


def linked_files(files: Iterable[Path], root: Path) -> set[Path]:
    """Return the files of every type that code and data files name, also through each other.

    A name that no file has is left out, like all names in a file that cannot be read.
    """
    look = theme.Theme()
    with suppress(SpecError):
        look = theme.load(root)
    waiting = [(file, file) for file in files if _names_files(file, root)]
    seen = set(waiting)
    texts: dict[Path, set[str]] = {}
    found: set[Path] = set()
    while waiting:
        source, page = waiting.pop()
        if source not in texts:
            texts[source] = set()
            with suppress(OSError, ValueError):
                written = _texts(source, root, look)
                texts[source] = {name for name in (*written, *map(_path, written)) if _WITH_ENDING.fullmatch(name)}
        links = {file for name in texts[source] if (file := _find(name, source, page, root))}
        code = {file for file in links if _names_files(file, root)}
        new = {(file, file if file.suffix.lower() in PAGES else page) for file in code} - seen
        waiting += new
        seen |= new
        found |= links
    return found
