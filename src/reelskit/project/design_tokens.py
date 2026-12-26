"""Reads the Design Tokens format, version 2025.10 and the older drafts that still write values as text."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, NamedTuple

from reelskit.project.assets import safe_relative_path
from reelskit.schema import NUMBER_LIMIT, SpecError

COLOR, DIMENSION, DURATION, FONT, NUMBER, FILE = "color", "dimension", "duration", "fontFamily", "number", "file"
EXTENSION = "dev.zawstudio.reelskit"
FONT_TYPES = frozenset({".ttf", ".otf"})
FILE_FORM = f'"$extensions": {{"{EXTENSION}": {{"file": "work/assets/..."}}}}'
REM_PX = 16
_ROOT = "$root"
_OLD_EXPORT = 'tokens have "value" and "type" without $, export the file in the Design Tokens (DTCG) format'
_ALIAS = re.compile(r"\{([^{}]+)\}")
_HEX = re.compile(r"#(?:[0-9A-Fa-f]{3,4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})")
_FAMILY = re.compile(r"\s*[^\s,{}][^,{}]*")
_MEASURE = re.compile(r"(-?\d*\.?\d+)([a-z]+)")

type Value = str | float | tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Token:
    """One value of the brand. A color is ``#RRGGBB`` or ``#RRGGBBAA``, a length is in px and a duration in seconds.

    A font can have a ``file``. The format has no type for files, so a logo is only a name with a ``file``.
    """

    name: str
    kind: str
    value: Value = ""
    file: str = ""

    @property
    def short(self) -> str:
        """The name without its first group, so ``accent`` for ``color.accent``."""
        return self.name.partition(".")[2]


class _Resolved(NamedTuple):
    kind: str | None
    value: object
    file: str


def full_hex(color: str) -> str:
    """Write ``#abc`` as ``#AABBCC``. A color that is not transparent has six digits."""
    digits = color[1:] if len(color) > 5 else "".join(digit * 2 for digit in color[1:])
    return f"#{digits.upper()}".removesuffix("FF") if len(digits) == 8 else f"#{digits.upper()}"


def _is_number(raw: object) -> bool:
    return isinstance(raw, (int, float)) and not isinstance(raw, bool) and abs(raw) < NUMBER_LIMIT


def _channels(raw: object) -> str | None:
    """Return the hex digits of numbers from 0 to 1, or None when one of them is something else."""
    values = [0 if item == "none" else item for item in raw] if isinstance(raw, list) else []
    levels = [round(value * 255) for value in values if _is_number(value)]
    fits = len(levels) == len(values) and all(0 <= level <= 255 for level in levels)
    return "".join(f"{level:02X}" for level in levels) if fits else None


def _color(raw: object) -> str:
    if isinstance(raw, str) and _HEX.fullmatch(raw):
        return full_hex(raw)
    if not isinstance(raw, dict):
        raise ValueError('must be a color such as "#FF3B30" or an object with colorSpace and components')
    alpha, fallback = _channels([raw.get("alpha", 1)]), raw.get("hex")
    if alpha is None:
        raise ValueError("alpha must be a number from 0 to 1")
    if raw.get("colorSpace") == "srgb":
        digits = _channels(raw.get("components"))
        if digits is None or len(digits) != 6:
            raise ValueError("components must be three numbers from 0 to 1")
        return full_hex(f"#{digits}{alpha}")
    if not isinstance(fallback, str) or not re.fullmatch("#[0-9A-Fa-f]{6}", fallback):
        raise ValueError(f'reels reads only srgb, so a color in {raw.get("colorSpace")} needs "hex": "#RRGGBB"')
    return full_hex(f"{fallback}{alpha}")


def _measure(raw: object, units: dict[str, float], example: str) -> float:
    if isinstance(raw, str) and (match := _MEASURE.fullmatch(raw.strip())):
        raw = {"value": float(match[1]), "unit": match[2]}
    value, unit = (raw.get("value"), raw.get("unit")) if isinstance(raw, dict) else (None, None)
    if isinstance(value, (int, float)) and _is_number(value) and isinstance(unit, str) and unit in units:
        return round(float(value) * units[unit], 6)
    raise ValueError(f"must be {example} with the unit {' or '.join(units)}")


def _dimension(raw: object) -> float:
    return _measure(raw, {"px": 1, "rem": REM_PX}, '{"value": 96, "unit": "px"} or "96px",')


def _duration(raw: object) -> float:
    return _measure(raw, {"ms": 0.001, "s": 1}, '{"value": 300, "unit": "ms"} or "300ms",')


def _number(raw: object) -> float:
    if isinstance(raw, (int, float)) and _is_number(raw):
        return float(raw)
    raise ValueError("must be a number")


def _families(raw: object) -> tuple[str, ...]:
    names = raw if isinstance(raw, list) else [raw]
    families = tuple(name.strip() for name in names if isinstance(name, str) and _FAMILY.fullmatch(name))
    if names and len(families) == len(names):
        return families
    raise ValueError('must be a font name or a list of font names, such as ["Archivo Black", "sans-serif"]')


_READERS: dict[str, Callable[[object], Value]] = {
    COLOR: _color,
    DIMENSION: _dimension,
    DURATION: _duration,
    FONT: _families,
    NUMBER: _number,
}


def _file(node: dict[str, Any]) -> str:
    """Return the path that a token or a group has in the extension of this kit."""
    extensions = node.get("$extensions")
    own = extensions.get(EXTENSION) if isinstance(extensions, dict) else None
    if own is None:
        return ""
    if not isinstance(own, dict) or not isinstance(own.get("file"), str) or not own["file"].strip():
        raise ValueError(f'{EXTENSION} must be an object with "file", a path from the folder where reels runs')
    return safe_relative_path(own["file"]).as_posix()


class _Document:
    """The tokens of one file by their full names, with the type that each one gets from its groups."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.nodes: dict[str, tuple[dict[str, Any], str | None]] = {}
        self.problems: list[str] = []
        self.notes: list[str] = []
        self._collect(data, "", None)
        self.targets = [name for name, (node, _) in self.nodes.items() if "$value" in node]

    def _collect(self, node: dict[str, Any], name: str, kind: str | None) -> None:
        kind, label = node.get("$type", kind), name or "the file"
        if not isinstance(kind, str | None):
            self.problems.append(f"{label}: $type must be text")
            kind = None
        children = {key: child for key, child in node.items() if not key.startswith("$") or key == _ROOT}
        if name and ("$value" in node or "$extensions" in node):
            self.nodes[name] = (node, kind)
        if "$value" in node and children:
            self.problems.append(f"{label} has a $value and holds {', '.join(children)}, move its value to {_ROOT}")
        self.notes += [
            f"{name}: {key} is not supported, write the values or aliases such as {{color.accent}}"
            for key in ("$ref", "$extends")
            if key in node
        ]
        for key, child in children.items():
            path = f"{name}.{key}" if name else key
            if not isinstance(child, dict):
                other = f"{path} is not a token, write a group or an object with a $value"
                self.problems.append(_OLD_EXPORT if key in ("value", "type") else other)
            elif set("{}.") & set(key):
                self.problems.append(f"{path}: a name cannot have a dot or curly brackets")
            else:
                self._collect(child, path, kind)

    def _target(self, alias: str) -> str:
        """Return the name that an alias points to, or explain why it points to nothing."""
        if alias in self.targets:
            return alias
        if f"{alias}.{_ROOT}" in self.targets:
            raise ValueError(f"{{{alias}}} is a group, write {{{alias}.{_ROOT}}}")
        close = get_close_matches(alias, self.targets, n=1)
        raise ValueError(f"{{{alias}}} is not a token" + (f", did you mean {{{close[0]}}}?" if close else ""))

    def resolve(self, name: str, chain: tuple[str, ...] = ()) -> _Resolved:
        """Follow the aliases of a token to its value. It has the type of its target unless it names its own."""
        if name in chain:
            raise ValueError(f"the aliases form a loop: {' -> '.join((*chain[chain.index(name) :], name))}")
        node, inherited = self.nodes[name]
        value, file = node.get("$value"), _file(node)
        alias = _ALIAS.fullmatch(value) if isinstance(value, str) else None
        if alias is None:
            return _Resolved(inherited, value, file)
        target = self.resolve(self._target(alias[1]), (*chain, name))
        own = node.get("$type")
        return _Resolved(own if isinstance(own, str) else target.kind, target.value, file or target.file)

    def token(self, name: str) -> Token | None:
        """Read one token. A group without a value counts only when it has a file."""
        node, _ = self.nodes[name]
        kind, value, file = self.resolve(name)
        public = name.removesuffix(f".{_ROOT}")
        if "$value" not in node:
            return Token(public, FILE, file=file) if file else None
        if kind is None:
            raise ValueError('has no type, add "$type" to it or to its group')
        if kind == FILE:
            raise ValueError(f"a file has no $value, write {FILE_FORM} instead")
        if kind not in _READERS:
            return Token(public, kind)
        if kind == FONT and file and not file.lower().endswith(tuple(FONT_TYPES)):
            raise ValueError(f"{file} must be a TTF or OTF file, because both engines read them")
        return Token(public, kind, _READERS[kind](value), file)


def _typo(kind: str) -> str:
    """Suggest the type that a wrong name such as ``Color`` or ``colour`` stands for."""
    known = {name.lower(): name for name in _READERS}
    close = get_close_matches(kind.lower(), known, n=1, cutoff=0.8)
    return f" (did you mean {known[close[0]]}?)" if close else ""


def _skipped(tokens: list[Token]) -> list[str]:
    names: dict[str, list[str]] = {}
    for token in tokens:
        names.setdefault(token.kind, []).append(token.name)
    return [
        f"skipped the type {kind}{_typo(kind)}, which reels does not use: {', '.join(found)}"
        for kind, found in names.items()
    ]


def read_tokens(data: dict[str, Any], where: str) -> tuple[tuple[Token, ...], tuple[str, ...]]:
    """Return the tokens that a film can use and notes about the rest, or raise a SpecError with every problem."""
    document = _Document(data)
    problems, tokens = list(dict.fromkeys(document.problems)), []
    for name in document.nodes:
        try:
            tokens.append(document.token(name))
        except ValueError as error:
            problems.append(f"{name}: {error}")
    found = [token for token in tokens if token is not None]
    known = [token for token in found if token.kind in (*_READERS, FILE)]
    notes = document.notes + _skipped([token for token in found if token not in known])
    if not known and not problems:
        nothing = "no color, font, size or file with a $value found, export it in the Design Tokens (DTCG) format"
        problems = [nothing, *notes]
    if problems:
        raise SpecError([f"{where}: {problem}" for problem in problems])
    return tuple(known), tuple(notes)
