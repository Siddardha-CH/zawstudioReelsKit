from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import MISSING, fields, is_dataclass
from difflib import get_close_matches
from keyword import iskeyword
from pathlib import Path
from types import NoneType, UnionType
from typing import Any, cast, get_args, get_origin, get_type_hints

NUMBER_LIMIT = 1e15
OBSOLETE = "obsolete"
SCHEMA_FIELD = "$schema"
_EXPECTED = {str: "text", int: "a whole number", float: "a number", bool: "true or false"}


class SpecError(ValueError):
    """Every problem found at once, for example in one project file. Each of them is a text of its own."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def read_object(path: Path) -> dict[str, Any]:
    """Read a JSON object, also from a file saved with a UTF-8 BOM, as Windows PowerShell 5.1 does."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise SpecError([f"{path.name}: is not saved as UTF-8, save it again with the UTF-8 encoding"]) from None
    except ValueError as error:
        raise SpecError([f"{path.name}: invalid JSON: {error}"]) from None
    if not isinstance(data, dict):
        raise SpecError([f"{path.name}: must hold a JSON object"])
    return data


def _scalar(kind: type, raw: object) -> str | int | float | bool | None:
    """Return the value in the wanted type, or None when it does not fit. NaN and infinity never fit."""
    if kind in (str, bool):
        return raw if isinstance(raw, kind) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not abs(raw) < NUMBER_LIMIT:
        return None
    if kind is float:
        return float(raw)
    return int(raw) if raw == int(raw) else None


def _items(kinds: tuple[Any, ...], raw: object, where: str, problems: list[str]) -> tuple[Any, ...]:
    if not isinstance(raw, list):
        problems.append(f"{where} must be a list")
        return ()
    if kinds[-1] is Ellipsis:
        kinds = kinds[:1] * len(raw)
    if len(raw) != len(kinds):
        problems.append(f"{where} must have {len(kinds)} values")
        return ()
    pairs = zip(kinds, raw, strict=True)
    return tuple(_value(kind, item, f"{where} item {index}", problems) for index, (kind, item) in enumerate(pairs, 1))


def _entries(kind: Any, raw: object, where: str, problems: list[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        problems.append(f"{where} must be an object")
        return {}
    return {name: _value(kind, item, f"{where} {name}", problems) for name, item in raw.items()}


def _value(kind: Any, raw: object, where: str, problems: list[str]) -> Any:
    """Convert one value. A field typed ``object`` keeps any value, because its own rule checks it later."""
    if kind is object:
        return raw
    if isinstance(kind, UnionType):
        inner = next(option for option in get_args(kind) if option is not NoneType)
        return None if raw is None else _value(inner, raw, where, problems)
    if get_origin(kind) is tuple:
        return _items(get_args(kind), raw, where, problems)
    if get_origin(kind) is Mapping:
        return _entries(get_args(kind)[1], raw, where, problems)
    if is_dataclass(kind):
        return _object(cast("type", kind), raw, where, problems)
    value = _scalar(kind, raw)
    if value is None:
        problems.append(f"{where} must be {_EXPECTED[kind]}")
    return value


def _unknown(names: list[str], known: list[str]) -> list[str]:
    """Suggest the closest field for every typing error and list the other names together."""
    close = {name: get_close_matches(name.lower(), known, n=1) for name in names}
    typos = [f"unknown field {name}, did you mean {match[0]}?" for name, match in close.items() if match]
    others = [name for name, match in close.items() if not match]
    return typos + ([f"unknown fields: {', '.join(others)}"] if others else [])


def _json_name(field: str) -> str:
    """Return the name of a field in the file. A dataclass writes a Python keyword with ``_`` at its end: ``from_``."""
    name = field.removesuffix("_")
    return name if iskeyword(name) else field


def _object(cls: type, raw: object, where: str, problems: list[str]) -> Any:
    if not isinstance(raw, dict):
        problems.append(f"{where} must be an object")
        return None
    found: list[str] = []
    hints = get_type_hints(cls)
    names = {_json_name(field): field for field in hints}
    required = [
        _json_name(item.name) for item in fields(cls) if item.default is MISSING and item.default_factory is MISSING
    ]
    current = [_json_name(item.name) for item in fields(cls) if OBSOLETE not in item.metadata]
    found += [f"{where}: {problem}" for problem in _unknown(sorted(set(raw) - set(names)), current)]
    if missing := sorted(set(required) - set(raw)):
        found.append(f"{where}: missing fields: {', '.join(missing)}")
    values = {
        field: _value(hints[field], raw[name], f"{where}: {name}", found)
        for name, field in names.items()
        if name in raw
    }
    if not found:
        try:
            return cls(**values)
        except ValueError as error:
            found.append(f"{where}: {error}")
    problems += found
    return None


def build[T](cls: type[T], raw: object, where: str) -> T:
    """Create a dataclass from JSON values and report every wrong field with its place in the file.

    ``$schema`` tells an editor how to check the file, so it is not a field of the kit.
    """
    if isinstance(raw, dict):
        raw = {name: value for name, value in raw.items() if name != SCHEMA_FIELD}
    problems: list[str] = []
    result = _object(cls, raw, where, problems)
    if problems:
        raise SpecError(problems)
    return cast("T", result)
