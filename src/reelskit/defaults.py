"""Defaults of the repository and of the user from ``reels.toml``.

A command option wins, then a project file, then the ``reels.toml`` of the folder where reels runs, then the one in the
user's folder, then the built-in value. A new setting is one line in ``SETTINGS`` and a call of ``choose`` where a
command needs it.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from typing import Any

from reelskit.delivery.profiles import PLATFORMS, QUALITIES, pick
from reelskit.integrations.tokens import env_var_for
from reelskit.schema import SpecError

FILE_NAME = "reels.toml"
BUILT_IN = "built-in value"
_SECRET = re.compile(
    r"token|passw|passphrase|pwd|secret|credential|cookie|(api|private|access)[ _-]?key", re.IGNORECASE
)
_LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|\d{3}))?")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True, slots=True)
class Setting:
    """A name in ``reels.toml``. ``read`` checks its value and gets the folder of the file for a relative path."""

    built_in: Any
    read: Callable[[object, Path], Any]
    purpose: str


@dataclass(frozen=True, slots=True)
class Value:
    value: Any
    source: str


@dataclass(frozen=True, slots=True)
class Defaults:
    """The value of every setting, the files that were read and the names in them that no setting has."""

    values: Mapping[str, Value]
    files: tuple[Path, ...]
    warnings: tuple[str, ...]


def user_folder() -> Path | None:
    try:
        return Path.home()
    except RuntimeError:
        return None


def _name_from(options: Mapping[str, Any], label: str) -> Callable[[object, Path], str]:
    def read(raw: object, _: Path) -> str:
        if not isinstance(raw, str):
            raise ValueError(f"{label} must be a name in quotes")
        pick(options, raw, label)
        return raw

    return read


def _workers(raw: object, _: Path) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError("workers must be a whole number, 1 or more")
    return raw


def _language(raw: object, _: Path) -> str:
    if not isinstance(raw, str) or not _LANGUAGE.fullmatch(raw):
        raise ValueError('language must be a language code, such as "pl" or "en-US"')
    return raw


def _output(raw: object, folder: Path) -> Path:
    """Read a folder. TOML turns ``\\f`` in ``"D:\\films"`` into a control character, so such a path is a mistake."""
    if not isinstance(raw, str) or not raw.strip() or _CONTROL.search(raw):
        raise ValueError("output must be a folder, written with / or in single quotes, such as 'D:\\films'")
    if not raw.startswith("~"):
        return folder / raw
    home = user_folder()
    first, *rest = Path(raw).parts
    if first != "~" or home is None:
        raise ValueError(f"output cannot start with {first}, write ~/ for your user folder or the whole path")
    return home.joinpath(*rest)


SETTINGS = {
    "platform": Setting("all", _name_from(PLATFORMS, "platform"), "where a film is published"),
    "quality": Setting("standard", _name_from(QUALITIES, "quality"), "quality of a render"),
    "workers": Setting(6, _workers, "browsers that draw an animated film at the same time"),
    "language": Setting(None, _language, "language of your films, no command uses it yet"),
    "output": Setting(None, _output, "folder that gets a folder with the results of every project"),
}


def places() -> dict[str, Path]:
    """Return the folder of each file that exists, under its name for messages. The file that wins comes first."""
    folders = {FILE_NAME: Path()}
    home = user_folder()
    if home is not None and home.resolve() != Path.cwd().resolve():
        folders[f"~/{FILE_NAME}"] = home
    return {name: folder for name, folder in folders.items() if (folder / FILE_NAME).is_file()}


def _parse(path: Path) -> dict[str, Any]:
    """Read the file, also when it was saved with a UTF-8 BOM, as Windows PowerShell 5.1 does."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError("is not saved as UTF-8, save it again with the UTF-8 encoding") from None
    except tomllib.TOMLDecodeError as error:
        hint = "Write a text in quotes, and a Windows folder with / or in single quotes"
        raise ValueError(f"invalid TOML: {error}. {hint}") from None


def _names(content: object) -> Iterator[str]:
    """Return every name in the file, however deep it stands."""
    if isinstance(content, dict):
        yield from content
        content = list(content.values())
    if isinstance(content, list):
        for item in content:
            yield from _names(item)


def _secrets(content: Mapping[str, Any]) -> Iterator[str]:
    """Refuse a secret by its name. The value never gets into a message."""
    place = f"an environment variable, such as {env_var_for('service')}"
    names = (name for name in _names(content) if _SECRET.search(name))
    return (f"a secret does not belong here, move {name} to {place}" for name in names)


def _unknown(name: str) -> str:
    match = get_close_matches(name.lower(), SETTINGS, n=1)
    return f"unknown name {name}, " + (f"did you mean {match[0]}?" if match else f"it can be {', '.join(SETTINGS)}")


def _read(label: str, folder: Path, problems: list[str], warnings: list[str]) -> dict[str, Value]:
    """Return the valid settings of one file, and add everything else to the two lists."""
    try:
        content = _parse(folder / FILE_NAME)
    except ValueError as error:
        problems.append(f"{label}: {error}")
        return {}
    problems += [f"{label}: {secret}" for secret in _secrets(content)]
    found = {}
    for name, raw in content.items():
        if name not in SETTINGS:
            warnings.append(f"{label}: {_unknown(name)}")
            continue
        try:
            found[name] = Value(SETTINGS[name].read(raw, folder), f"set in {label}")
        except ValueError as error:
            problems.append(f"{label}: {error}")
    return found


def load() -> Defaults:
    """Read both files. Each of them may be missing, and a wrong value stops with every problem at once."""
    problems: list[str] = []
    warnings: list[str] = []
    values = {name: Value(setting.built_in, BUILT_IN) for name, setting in SETTINGS.items()}
    found = places()
    for label, folder in reversed(found.items()):
        values |= _read(label, folder, problems, warnings)
    if problems:
        raise SpecError(problems)
    return Defaults(values, tuple(folder / FILE_NAME for folder in found.values()), tuple(warnings))


def choose(name: str, *given: tuple[Any, str]) -> Value:
    """Return the first set value. ``given`` holds the command option and the project value with their sources."""
    return next((Value(*option) for option in given if option[0] is not None), None) or load().values[name]
