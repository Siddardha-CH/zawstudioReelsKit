"""Writes the cues of a film page under the pictures of its review sheet."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path

from reelskit.motion.spec import MotionSpec
from reelskit.project.canvas import Label, choose_font, wrap
from reelskit.sound.cues import Cue, moments

PICTURE_WIDTH = 360
TEXT_SIZE, LINE, MARGIN = 28, 36, 10
MOST_LINES = 3
SINGLE_REACH_S = 0.5
ROUNDING_S = 1e-6
INK = "#202020"


def _by_picture(cues: Sequence[Cue], times: Sequence[float]) -> dict[int, list[Cue]]:
    """Give each cue to the nearest picture. A cue farther than half the widest gap of the sheet belongs to none."""
    gaps = [later - earlier for earlier, later in pairwise(sorted(times))]
    reach = max(gaps, default=0) / 2 or SINGLE_REACH_S
    found: dict[int, list[Cue]] = {}
    for cue in cues:
        distance, index = min((abs(cue.at - time), index) for index, time in enumerate(times))
        if distance <= reach + ROUNDING_S:
            found.setdefault(index, []).append(cue)
    return found


def _lines(cues: Sequence[Cue]) -> list[str]:
    texts = [f"{cue.sound} {moments([cue])}" for cue in cues]
    if len(texts) > MOST_LINES:
        shown = MOST_LINES - 1
        texts = [*texts[:shown], f"and {len(texts) - shown} more"]
    return [wrap(text, PICTURE_WIDTH - 2 * MARGIN, TEXT_SIZE, 1)[0] for text in texts]


def strip_filter(cues: Sequence[Cue], times: Sequence[float], spec: MotionSpec, folder: Path) -> str:
    """Return the filters that add a white strip with the cues under every picture. A film without cues needs none.

    ffmpeg has to run in ``folder``, because the font and the texts are saved there.
    """
    heard = [cue for cue in cues if cue.at < spec.duration]
    lines = {index: _lines(near) for index, near in _by_picture(heard, times).items()}
    if not lines:
        return ""
    shutil.copyfile(choose_font(text for texts in lines.values() for text in texts), folder / "font")
    height = 2 * round(PICTURE_WIDTH * spec.height / spec.width / 2)
    filters = [f"pad=iw:ih+{2 * MARGIN + LINE * max(map(len, lines.values()))}:0:0:white"]
    for index, texts in lines.items():
        for row, text in enumerate(texts, start=1):
            file = folder / f"{index}-{row}.txt"
            file.write_text(text, encoding="utf-8")
            label = Label(MARGIN, height + LINE * row, text, TEXT_SIZE, INK)
            filters.append(f"{label.filter(file.name)}:enable='eq(n,{index})'")
    return ",".join(filters)
