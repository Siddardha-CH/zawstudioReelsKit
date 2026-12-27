"""Writes captions as SubRip text, the content of an SRT file."""

from __future__ import annotations

from collections.abc import Sequence

from reelskit.project.captions import Caption


def _moment(milliseconds: int) -> str:
    seconds, rest = divmod(milliseconds, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},{rest:03}"


def _block(number: int, caption: Caption) -> str:
    """Write one caption. An empty line would end it early, and a caption without any length would never show."""
    start = round(caption.start * 1000)
    end = max(start + 1, round(caption.end * 1000))
    lines = [line.strip() for line in caption.text.splitlines() if line.strip()]
    return "\n".join([str(number), f"{_moment(start)} --> {_moment(end)}", *lines])


def subrip(captions: Sequence[Caption]) -> str:
    return "\n\n".join(_block(number, caption) for number, caption in enumerate(captions, start=1)) + "\n"
