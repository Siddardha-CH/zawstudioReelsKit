"""Finds the font files of a film page."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

FONT_FILES = frozenset({".ttf", ".otf", ".ttc"})
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_STYLESHEET = re.compile(r"""<link\b(?=[^>]*\bstylesheet\b)[^>]*?\bhref\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_FONT_RULE = re.compile(r"@font-face\s*\{([^}]*)\}", re.IGNORECASE)
_ADDRESS = re.compile(r"""\burl\(\s*["']?([^"')]+)""", re.IGNORECASE)


def _local(base: str, link: str) -> str | None:
    """Return the path from the repository root that a link leads to, or None for a file from somewhere else."""
    address = urlsplit(urljoin(base, link.strip()))
    return None if address.scheme or address.netloc else unquote(address.path).lstrip("/")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def font_files(page: str, root: Path) -> list[str]:
    """Return the files of the ``@font-face`` rules of a page and its stylesheets, as paths from the root.

    The list is empty when a stylesheet or a font comes from somewhere else or is not a TrueType or OpenType file,
    because such a font can have any character.
    """
    html, home = _read(root / page), Path(page).as_posix()
    sheets = [_local(f"/{home}", link) for link in _STYLESHEET.findall(html)]
    styles = {home: html} | {sheet: _read(root / sheet) for sheet in sheets if sheet is not None}
    found: dict[str, None] = {}
    for base, style in styles.items():
        for rule in _FONT_RULE.findall(_COMMENT.sub("", style)):
            paths = [path for link in _ADDRESS.findall(rule) if (path := _local(f"/{base}", link)) is not None]
            files = [path for path in paths if Path(path).suffix.lower() in FONT_FILES and (root / path).is_file()]
            if not files:
                return []
            found |= dict.fromkeys(files)
    return [] if None in sheets else list(found)
