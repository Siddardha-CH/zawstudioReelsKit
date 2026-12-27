"""The look of a brand in one file: names for ``film.json`` and CSS variables for film pages."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from difflib import get_close_matches
from functools import cache
from math import cbrt, dist
from pathlib import Path
from typing import Any
from urllib.parse import quote

from reelskit.film.clip_fill import with_project_colors
from reelskit.project.design_tokens import (
    COLOR,
    DIMENSION,
    DURATION,
    FILE,
    FONT,
    NUMBER,
    Token,
    Value,
    full_hex,
    read_tokens,
)
from reelskit.project.workspace import THEME
from reelskit.schema import SpecError, read_object
from reelskit.standards import NEAR_COLOR_DISTANCE, NEAR_COLOR_STEPS

PREFIX = "brand."
FIELDS = {
    "color": (COLOR,),
    "background": (COLOR,),
    "font": (FONT,),
    "size": (DIMENSION, NUMBER),
    "logo": (FILE,),
    "fade_s": (DURATION,),
}
LABELS = {COLOR: "color", FONT: "font", DIMENSION: "size", FILE: "logo file", DURATION: "duration"}
UNITS = {DIMENSION: "px", DURATION: "s"}
SOURCES = frozenset({".css", ".html", ".js", ".mjs"})
GENERIC_FONTS = frozenset({"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"})
_VARIABLE = "--brand-"
_SOLID = len("#RRGGBB")
_ADD_THEME = f"{THEME.as_posix()}, add it or run `reels theme import <file>`"
_COLOR = re.compile(r"(?<![\w&/#-])#(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3,4})(?![\w-])")
_USED = re.compile(r"""(?:var|getPropertyValue)\(\s*["'`]?--brand-([\w-]+)["'`]?\s*\)""")
_WRITTEN = re.compile(r"--brand-[\w-]*")
_DECLARED = re.compile(r"""--brand-([\w-]+)(?:["'`]?\s*[:{]|["'`]\s*,)""")
_SET_STYLE = """{
  const brand = new CSSStyleSheet();
  brand.replaceSync(%s);
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, brand];
}"""


def _variable(name: str) -> str:
    """Name a CSS variable after a token. Dots, spaces and other signs become hyphens."""
    return _VARIABLE + re.sub(r"[^\w-]+", "-", name)


def _quoted(text: str) -> str:
    """Write text for CSS. A quote, a backslash or a line break in a font name must not end the value."""
    return '"' + re.sub(r'["\\\x00-\x1f]', lambda sign: f"\\{ord(sign[0]):x} ", text) + '"'


def _address(file: str) -> str:
    return f'url("/{quote(file)}")'


def _css_value(token: Token) -> str:
    if token.kind == FILE:
        return _address(token.file)
    if isinstance(token.value, tuple):
        own = [_quoted(PREFIX + token.name)] if token.file else []
        return ", ".join(own + [name if name in GENERIC_FONTS else _quoted(name) for name in token.value])
    return token.value if isinstance(token.value, str) else f"{token.value:.10g}{UNITS.get(token.kind, '')}"


def _described(token: Token) -> str:
    if token.kind == FILE:
        return token.file
    value = ", ".join(token.value) if isinstance(token.value, tuple) else _css_value(token)
    return f"{value} ({token.file})" if token.file else value


def _film_value(token: Token) -> Value:
    """Return the value for ``film.json``. A size is a whole number there, so 102.4 px becomes 102."""
    if token.kind == FONT and not token.file:
        raise ValueError(f"{PREFIX}{token.name} has no font file, add one to it in {THEME.as_posix()}")
    if token.kind == COLOR and len(str(token.value)) > _SOLID:
        raise ValueError(f"{PREFIX}{token.name} is transparent ({token.value}), use a solid color here")
    if token.kind in FIELDS["size"] and isinstance(token.value, (int, float)):
        return round(token.value)
    return token.file or token.value


@dataclass(frozen=True, slots=True)
class Theme:
    """The tokens of the theme file. Without the file it is empty and changes nothing."""

    tokens: tuple[Token, ...] = ()
    skipped: tuple[str, ...] = ()

    def _missing(self, name: str, fitting: list[Token], label: str) -> str:
        if not self.tokens:
            return f"{PREFIX}{name} needs {_ADD_THEME}"
        names = {option.lower(): option for token in fitting for option in (token.name, token.short) if option}
        close = get_close_matches(name.lower(), names, n=1)
        known = f"it has: {', '.join(map(self.film_name, fitting))}" if fitting else f"it has no {label}"
        advice = f"did you mean {PREFIX}{names[close[0]]}?" if close else known
        return f"{THEME.as_posix()} has no {label} named {PREFIX}{name}, {advice}"

    def find(self, name: str, kinds: tuple[str, ...]) -> Token:
        """Find a token by its full name, or by the name without its first group when only one token has it."""
        fitting = [token for token in self.tokens if token.kind in kinds]
        exact = [token for token in fitting if token.name == name]
        found = exact or [token for token in fitting if name and token.short == name]
        if len(found) > 1:
            names = " or ".join(PREFIX + token.name for token in found)
            raise ValueError(f"{PREFIX}{name} can mean {names}, write the full name")
        if not found:
            raise ValueError(self._missing(name, fitting, LABELS[kinds[0]]))
        return found[0]

    def film_name(self, token: Token) -> str:
        """Return the shortest name of a token that ``film.json`` can use."""
        kinds = next(kinds for kinds in FIELDS.values() if token.kind in kinds)
        with suppress(ValueError):
            if token.short and self.find(token.short, kinds) == token:
                return PREFIX + token.short
        return PREFIX + token.name

    def _short_variables(self) -> dict[str, Token]:
        """Return the colors by a variable without their first group, when no other token has that variable."""
        colors = [token for token in self.tokens if token.kind == COLOR and token.short]
        uses = Counter([_variable(token.short) for token in colors] + [_variable(token.name) for token in self.tokens])
        return {name: token for token in colors if uses[name := _variable(token.short)] == 1}

    def variables(self) -> dict[str, str]:
        """Return the CSS variables. A color can have two, one with its full name and a short one."""
        names = self._short_variables() | {_variable(token.name): token for token in self.tokens}
        return {name: _css_value(token) for name, token in names.items()}

    def shared_variables(self) -> list[str]:
        """Name the tokens that have one CSS variable for two values, because dots and spaces become hyphens."""
        names: dict[str, dict[str, str]] = {}
        for token in self.tokens:
            names.setdefault(_variable(token.name), {})[token.name] = _css_value(token)
        return [
            f"{THEME.name}: {' and '.join(values)} have the same CSS variable {name}, rename one of them"
            for name, values in names.items()
            if len(set(values.values())) > 1
        ]

    def rows(self) -> list[tuple[str, str, str, str]]:
        """Describe every token by its name in ``film.json``, its type, its CSS variable and its value."""
        short = {token: name for name, token in self._short_variables().items()}
        return [
            (self.film_name(token), token.kind, short.get(token, _variable(token.name)), _described(token))
            for token in self.tokens
        ]

    def solid_colors(self) -> list[str]:
        colors = [str(token.value) for token in self.tokens if token.kind == COLOR]
        return [color for color in colors if len(color) == _SOLID]

    def missing_files(self, root: Path) -> list[str]:
        """Name the font and logo files that are not in place."""
        found = [token for token in self.tokens if token.file and not (root / token.file).is_file()]
        return [f"{THEME.name}: missing file {token.file} of {self.film_name(token)}" for token in found]

    def page_files(self, code: str) -> list[str]:
        """Return the theme file and its fonts and logos that a film page uses, or nothing for a page without them.

        A script can build a name, so ``--brand-font-`` stands for every font, and the path of the theme for every file.
        """
        names = set(_WRITTEN.findall(code))
        starts = tuple(name for name in names if name.endswith("-"))
        if f"{THEME.parent.name}/{THEME.name}" in code:
            starts = ("",)
        if not names and not starts:
            return []
        files = {_variable(token.name): token.file for token in self.tokens if token.file}
        return [THEME.as_posix(), *(files[name] for name in files if name in names or name.startswith(starts))]


def read(path: Path) -> Theme:
    return Theme(*read_tokens(read_object(path), path.name))


def load(root: Path) -> Theme:
    path = root / THEME
    return read(path) if path.is_file() else Theme()


def font_files(root: Path) -> list[str]:
    """Return the font files of the theme that are in place."""
    files = [token.file for token in load(root).tokens if token.kind == FONT and token.file]
    return [file for file in files if (root / file).is_file()]


def problems(root: Path) -> list[str]:
    """Return what is wrong in the theme file."""
    try:
        load(root)
    except SpecError as error:
        return error.problems
    return []


def _kinds(field: str) -> tuple[str, ...]:
    """Return the types that fit a field, also one with a longer name such as ``box_color``."""
    return next((kinds for name, kinds in FIELDS.items() if field == name or field.endswith(f"_{name}")), ())


class _Names:
    """Replaces the names in the raw data of a text film and collects what is wrong with them."""

    def __init__(self, root: Path, theme: Theme) -> None:
        self.root, self.theme = root, theme
        self.files: list[str] = []
        self.problems: list[str] = []

    def replace(self, raw: Any, field: str, where: str) -> Any:
        if isinstance(raw, dict):
            return {key: self.replace(item, key, f"{where}: {key}") for key, item in raw.items()}
        if isinstance(raw, list):
            return [self.replace(item, field, f"{where} item {index}") for index, item in enumerate(raw, 1)]
        kinds = _kinds(field)
        if not kinds or not isinstance(raw, str) or not raw.startswith(PREFIX) or (self.root / raw).is_file():
            return raw
        self.files.append(THEME.as_posix())
        try:
            token = self.theme.find(raw.removeprefix(PREFIX), kinds)
            self.files += [token.file] if token.file else []
            return _film_value(token)
        except ValueError as error:
            self.problems.append(f"{where}: {error}")
            return raw

    def film(self, raw: Any) -> Any:
        """Replace the names in a whole film and add the colors of the brand that its clips leave out."""
        named, brand = self.replace(raw, "", "film.json"), self.theme.solid_colors()
        complete = with_project_colors(named, brand)
        if brand and complete != named:
            self.files.append(THEME.as_posix())
        return complete


def apply(film: dict[str, Any], root: Path) -> dict[str, Any]:
    """Replace every brand name in ``film.json``. The path of a real file, such as ``brand.ttf``, stays."""
    names = _Names(root, load(root))
    result: dict[str, Any] = names.film(film)
    if names.problems:
        raise SpecError(names.problems)
    return result


def film_files(film: Any, root: Path, theme: Theme) -> list[str]:
    """Return the theme file and its fonts and logos that ``film.json`` names. A wrong name does not count."""
    names = _Names(root, theme)
    names.film(film)
    return names.files


def _font_face(token: Token) -> str:
    family = _quoted(PREFIX + token.name)
    return f"@font-face {{ font-family: {family}; src: {_address(token.file)}; font-weight: 1 1000 }}"


def page_script(root: Path) -> str:
    """Return the script that gives a film page the values and fonts of the theme before the page runs.

    The page can still replace a value, because ``:where`` has no weight in CSS. The weight range of a font stops the
    browser from making a bold file bolder, so the letters are the same as in a text film.
    """
    theme = load(root)
    faces = "".join(_font_face(token) for token in theme.tokens if token.kind == FONT and token.file)
    values = "; ".join(f"{name}: {value}" for name, value in theme.variables().items())
    return _SET_STYLE % json.dumps(f"{faces}:where(:root) {{ {values} }}") if values else ""


@cache
def _oklab(color: str) -> tuple[float, float, float]:
    """Convert ``#RRGGBB`` to OKLab with the numbers from https://bottosson.github.io/posts/oklab/."""
    levels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    r, g, b = (level / 12.92 if level <= 0.04045 else ((level + 0.055) / 1.055) ** 2.4 for level in levels)
    long = cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    medium = cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    short = cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short,
        1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short,
    )


def color_distance(first: str, second: str) -> float:
    """Return how different two colors look. The transparency does not count."""
    return dist(_oklab(first[:_SOLID]), _oklab(second[:_SOLID]))


def is_near(first: str, second: str) -> bool:
    """Tell if two colors look the same. Close to black even one step of red, green and blue is far in OKLab."""
    levels = zip(*(bytes.fromhex(color[1:_SOLID]) for color in (first, second)), strict=True)
    return color_distance(first, second) <= NEAR_COLOR_DISTANCE or all(
        abs(one - other) <= NEAR_COLOR_STEPS for one, other in levels
    )


def _near_colors(text: str, theme: Theme) -> list[str]:
    """Name each color that is almost, but not exactly, a color of the brand."""
    brand = {str(token.value)[:_SOLID]: token for token in reversed(theme.tokens) if token.kind == COLOR}
    notes: list[str] = []
    for written in dict.fromkeys(_COLOR.findall(text) if brand else []):
        color = full_hex(written)[:_SOLID]
        near = [] if color in brand else [known for known in brand if is_near(known, color)]
        if near:
            nearest = min(near, key=lambda known: color_distance(known, color))
            name = theme.film_name(brand[nearest])
            notes.append(f"{written} is almost the brand color {nearest} ({name}), use that color")
    return notes


def _unset_variables(text: str, theme: Theme, declared: set[str]) -> list[str]:
    """Name each brand variable that has no value and no fallback, because CSS drops such a rule without an error."""
    known = {name.removeprefix(_VARIABLE) for name in theme.variables()}
    notes: list[str] = []
    for name in dict.fromkeys(_USED.findall(text)):
        if name not in known and name not in declared:
            close = get_close_matches(name, known, n=1)
            advice = f"did you mean {_VARIABLE}{close[0]}?" if close else f"add it to {THEME.as_posix()}"
            problem = f"has no value, {advice}" if known else f"needs {_ADD_THEME}"
            notes.append(f"{_VARIABLE}{name} {problem}")
    return notes


def _sources(project: Path) -> Iterator[Path]:
    """List the files of a project that hold colors. Hidden folders and packages are not a part of the film."""
    if (film := project / "data" / "film.json").is_file():
        yield film
    for path in sorted(project.rglob("*")):
        parts = path.relative_to(project).parts
        other = any(part.startswith(".") or part == "node_modules" for part in parts)
        if path.suffix.lower() in SOURCES and not other and path.is_file():
            yield path


def notes(project: Path, root: Path) -> list[str]:
    """Return what a person should look at: near colors, brand variables without a value and missing files."""
    theme = load(root)
    texts = {path: path.read_text(encoding="utf-8", errors="replace") for path in _sources(project)}
    declared = {name for text in texts.values() for name in _DECLARED.findall(text)}
    found: list[str] = []
    for path, text in texts.items():
        place = path.relative_to(project).as_posix()
        found += [f"{place}: {note}" for note in _near_colors(text, theme) + _unset_variables(text, theme, declared)]
    return found + theme.shared_variables() + theme.missing_files(root)
