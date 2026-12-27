"""Text that keeps its place in a table: names of folders can hold any character."""

from __future__ import annotations

from unicodedata import category, combining, east_asian_width, normalize

CUT = "..."
_UNSAFE = frozenset({"Cc", "Cs", "Zl", "Zp"})


def _char_width(char: str) -> int:
    if combining(char) or category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if east_asian_width(char) in "WF" else 1


def size_text(size: int) -> str:
    """Write a number of bytes in a unit that is easy to read. One kB has 1000 bytes."""
    for limit, unit in ((1e9, "GB"), (1e6, "MB"), (1e3, "kB")):
        if size >= limit:
            return f"{size / limit:.1f} {unit}"
    return f"{size} B"


def width(text: str) -> int:
    """Return how many columns a terminal needs. Chinese, Japanese and Korean letters and emoji take two."""
    return sum(map(_char_width, text))


def printable(text: str) -> str:
    """Replace line breaks and control characters, and drop hidden marks that change the direction of a line."""
    shown = (char for char in normalize("NFC", text) if category(char) != "Cf")
    return "".join("?" if category(char) in _UNSAFE else char for char in shown)


def _start(text: str, limit: int) -> str:
    used = 0
    for index, char in enumerate(text):
        used += _char_width(char)
        if used > limit:
            return text[:index]
    return text


def shorten(text: str, limit: int) -> str:
    """Cut the middle out of a long text, because names often differ only at the end."""
    if width(text) <= limit:
        return text
    tail = (limit - len(CUT)) // 2
    return _start(text, limit - len(CUT) - tail) + CUT + _start(text[::-1], tail)[::-1]
