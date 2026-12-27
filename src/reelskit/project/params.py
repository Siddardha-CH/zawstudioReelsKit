"""Values that a film takes from outside, such as a name or a price. ``params`` in the film file describes them."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import get_close_matches
from pathlib import Path
from types import MappingProxyType
from typing import Any

from reelskit.schema import NUMBER_LIMIT, SpecError, build, read_object

type Value = str | int | float | bool
type Given = Mapping[str, Entry]

FIELD = "params"
TEXT, NUMBER, INTEGER, BOOLEAN = "text", "number", "integer", "boolean"
EXPECTED = {
    TEXT: "text",
    NUMBER: "a number such as 49 or 49.99",
    INTEGER: "a whole number",
    BOOLEAN: "true or false",
}
MAX_NAME_LENGTH = 60
CODE_LENGTH = 8
SHOWN_LENGTH = 40
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_MARK = re.compile(r"\{ *([A-Za-z][A-Za-z0-9_]*) *\}")
_WORD = re.compile(r"\w+(?:\.\w+)*")
_GIVE_PARAMS = """{
  const params = Object.freeze(%s);
  let film = { params };
  Object.defineProperty(window, 'film', {
    configurable: true,
    enumerable: true,
    get: () => film,
    set(created) {
      if (Object.isExtensible(created)) created.params = params;
      film = created;
    },
  });
}"""


NOTHING: Given = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Entry:
    """A value for one parameter. ``where`` names its place in messages.

    A ``written`` value is the text of a command or a table, so the type of its parameter still has to be read from it.
    """

    where: str
    value: object
    written: bool = False


def as_text(value: Value) -> str:
    """Write a value as a film shows it: 49.0 as 49, never with an exponent, and true or false in small letters."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{Decimal(repr(value)):f}"
    return str(value)


def _quoted(value: object) -> str:
    """Quote a value in one short line."""
    text = " ".join(value.split()) if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return f"'{text[:SHOWN_LENGTH]}...'" if len(text) > SHOWN_LENGTH else f"'{text}'"


def _from_text(kind: str, text: str) -> object:
    """Read a written value. Text that does not fit the type stays text, so the check of the type names it."""
    if kind == BOOLEAN:
        return {"true": True, "false": False}.get(text.strip().lower(), text)
    if kind in (NUMBER, INTEGER) and _NUMBER.fullmatch(text.strip()):
        return float(text)
    return text


def _has_type(kind: str, value: object) -> bool:
    if kind == TEXT:
        return isinstance(value, str)
    if kind == BOOLEAN or isinstance(value, bool):
        return kind == BOOLEAN and isinstance(value, bool)
    if not isinstance(value, (int, float)) or not abs(value) < NUMBER_LIMIT:
        return False
    return kind == NUMBER or value == int(value)


@dataclass(frozen=True, slots=True)
class Param:
    """The rules for one value. The default makes sure that a film can be checked and rendered without any values."""

    type: str
    default: object
    min: float | None = None
    max: float | None = None
    max_length: int | None = None

    def __post_init__(self) -> None:
        if self.type not in EXPECTED:
            raise ValueError(f"type must be one of: {', '.join(EXPECTED)}, not {_quoted(self.type)}")
        if self.type not in (NUMBER, INTEGER) and (self.min is not None or self.max is not None):
            raise ValueError(f"min and max work only with the types {NUMBER} and {INTEGER}")
        if self.type != TEXT and self.max_length is not None:
            raise ValueError(f"max_length works only with the type {TEXT}")
        if self.max_length is not None and self.max_length < 1:
            raise ValueError("max_length must be 1 or more")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min must not be above max")
        if problem := self.problem(self.default):
            raise ValueError(f"default {problem}")

    def problem(self, value: object) -> str | None:
        """Say what is wrong with a value, or None when the film can use it."""
        if not _has_type(self.type, value):
            return f"must be {EXPECTED[self.type]}, not {_quoted(value)}"
        if isinstance(value, str) and self.max_length is not None and len(value) > self.max_length:
            return f"must have at most {self.max_length} characters, not {len(value)}"
        if isinstance(value, (int, float)) and not self._is_in_range(value):
            return f"must be {self._range()}, not {as_text(value)}"
        return None

    def _is_in_range(self, value: float) -> bool:
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)

    def _range(self) -> str:
        if self.min is None:
            return f"{as_text(self.max or 0)} or less"
        if self.max is None:
            return f"{as_text(self.min)} or more"
        return f"from {as_text(self.min)} to {as_text(self.max)}"


def file_part(text: str) -> str:
    """Write text for a file name: words in small letters of any language, with a hyphen between them."""
    return "-".join(_WORD.findall(unicodedata.normalize("NFC", text).lower()))


@dataclass(frozen=True, slots=True)
class Chosen:
    """The values of one film. ``changed`` holds those that differ from the default and so make it another film."""

    values: dict[str, Value] = field(default_factory=dict)
    changed: dict[str, Value] = field(default_factory=dict)

    @property
    def name(self) -> str:
        """Return the part of a file name for this film, for example ``price-49``. It is empty for the defaults.

        A code at its end keeps films apart whose values look the same in a file name, such as "Sale" and "SALE!".
        A dot in a text needs it too, because dots also stand between the parameters.
        """
        exact = [(name, as_text(value)) for name, value in self.changed.items()]
        parts = [(name, file_part(text) if isinstance(self.changed[name], str) else text) for name, text in exact]
        readable = ".".join(f"{name}-{text}" for name, text in parts)
        has_dot = any(isinstance(value, str) and "." in value for value in self.changed.values())
        if parts == exact and not has_dot and len(readable) <= MAX_NAME_LENGTH:
            return readable
        code = hashlib.sha256(json.dumps(self.changed).encode()).hexdigest()[:CODE_LENGTH]
        return f"{readable[:MAX_NAME_LENGTH].rstrip('.-')}.{code}"


def _unknown(name: str, known: Iterable[str]) -> str:
    """Explain a name without a parameter by the closest one, or by all of them."""
    names = {option.lower(): option for option in known}
    close = get_close_matches(name.lower(), names, n=1)
    advice = f"did you mean {names[close[0]]}?" if close else f"use one of: {', '.join(names.values())}"
    return f"there is no parameter {_quoted(name)}, {advice}"


def _alike(names: Iterable[str], place: str) -> list[str]:
    """Report names that differ only in the case of letters, because they give one file on Windows and macOS."""
    first: dict[str, str] = {}
    pairs = [(first.setdefault(name.lower(), name), name) for name in names if _NAME.fullmatch(name)]
    return [
        f"{place}: {FIELD}: {one} and {other} differ only in the case of their letters, rename one of them"
        for one, other in pairs
        if one != other
    ]


def describe(film: Mapping[str, Any], place: str) -> dict[str, Param]:
    """Read the rules of every parameter from the data of a film file, and report every wrong one."""
    raw = film.get(FIELD, {})
    if not isinstance(raw, dict):
        raise SpecError([f"{place}: {FIELD} must be an object"])
    problems = _alike(raw, place)
    found: dict[str, Param] = {}
    for name, rules in raw.items():
        if not _NAME.fullmatch(name):
            rule = "must start with a letter and have only the letters A to Z, digits and _"
            problems.append(f"{place}: {FIELD}: the name {_quoted(name)} {rule}")
            continue
        try:
            found[name] = build(Param, rules, f"{place}: {FIELD}: {name}")
        except SpecError as error:
            problems += error.problems
    if problems:
        raise SpecError(problems)
    return found


def _clean(value: Any) -> Value:
    """Return a checked value. A whole number has no decimal part, so a page and a text show the same."""
    result: Value = int(value) if isinstance(value, float) and value.is_integer() else value
    return result


def choose(film: Mapping[str, Any], place: str, given: Given) -> Chosen:
    """Return the values of a film: the given ones, and the defaults of the others. Every wrong value is reported."""
    params = describe(film, place)
    values = {name: _clean(param.default) for name, param in params.items()}
    changed: dict[str, Value] = {}
    problems: list[str] = []
    for name, entry in given.items():
        if not params:
            problems.append(f"{entry.where}: {place} has no parameters, describe {name} in its {FIELD} first")
        elif name not in params:
            problems.append(f"{entry.where}: {_unknown(name, params)}")
        else:
            is_text = entry.written and isinstance(entry.value, str)
            value = _from_text(params[name].type, str(entry.value)) if is_text else entry.value
            if problem := params[name].problem(value):
                problems.append(f"{entry.where}: {problem}")
            elif _clean(value) != values[name]:
                changed[name] = _clean(value)
    if problems:
        raise SpecError(problems)
    return Chosen(values | changed, {name: changed[name] for name in params if name in changed})


def without_film(given: Given) -> list[str]:
    """Report the values of a project that has no film to use them."""
    reason = "because the project has no motion.json or film.json yet"
    return [f"{entry.where}: there is no parameter {_quoted(name)}, {reason}" for name, entry in given.items()]


def without_rules(film: Mapping[str, Any]) -> dict[str, Any]:
    """Return the data of a film file without its rules, because a film holds the finished values."""
    return {name: value for name, value in film.items() if name != FIELD}


def place(start: str, name: str) -> str:
    """Name the place of a value in messages. A wrong name can hold any signs, so only its words stay."""
    return f"{start} {' '.join(re.findall(r'\w+', name))}".rstrip(" :")


def from_file(path: Path) -> dict[str, Entry]:
    """Read values from a JSON file such as ``{"price": 49, "name": "Summer sale"}``."""
    return {name: Entry(place(f"{path.name}:", name), value) for name, value in read_object(path).items()}


class _Texts:
    """Writes the values into the texts of the scenes and collects the marks that have no parameter."""

    def __init__(self, values: Mapping[str, Value]) -> None:
        self.values = values
        self.problems: list[str] = []

    def _filled(self, text: str, where: str) -> str:
        def value(mark: re.Match[str]) -> str:
            if mark[1] in self.values:
                return as_text(self.values[mark[1]])
            self.problems.append(f"{where}: {_unknown(mark[1], self.values)}")
            return mark[0]

        return _MARK.sub(value, text)

    def _item(self, raw: Any, where: str) -> Any:
        """Fill the ``text`` and the ``texts`` of a scene. The rules of a scene report every wrong type later."""
        if not isinstance(raw, dict):
            return raw
        filled = {"text": self._filled(raw["text"], where)} if isinstance(raw.get("text"), str) else {}
        blocks = {"texts": self.fill(raw["texts"], f"{where}: texts")} if "texts" in raw else {}
        return raw | filled | blocks

    def fill(self, raw: Any, where: str) -> Any:
        if not isinstance(raw, list):
            return raw
        return [self._item(item, f"{where} item {index}") for index, item in enumerate(raw, 1)]


def fill_texts(film: dict[str, Any], values: Mapping[str, Value], place: str) -> dict[str, Any]:
    """Replace marks such as ``{price}`` in the scene texts. A film without parameters keeps its braces."""
    if not values or "scenes" not in film:
        return film
    texts = _Texts(values)
    scenes = texts.fill(film["scenes"], f"{place}: scenes")
    if texts.problems:
        raise SpecError(texts.problems)
    return film | {"scenes": scenes}


def page_script(values: Mapping[str, Value]) -> str:
    """Return the script that gives a film page ``film.params`` before the page runs.

    The page replaces ``window.film`` when it creates its film, and the values are in the new one too.
    """
    return _GIVE_PARAMS % json.dumps(dict(values))
