"""Find the recordings with a changing frame rate. Phones and screen recorders drop pictures when they are busy."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Mapping
from itertools import pairwise
from pathlib import Path
from statistics import median_low
from typing import Any

from reelskit.delivery.video_input import video_input

TOLERANCE = 0.1
ROUNDING_S = 0.0015
IGNORED_SHARE = 0.01
RATE_ENTRIES = "r_frame_rate,avg_frame_rate,nb_frames"
_TIME = re.compile(r"^-?\d+\.\d+", re.MULTILINE)


def usual_rate(times: Iterable[float]) -> float | None:
    """Return the frame rate that a clip has most often when its rate changes, and None when it keeps one.

    MKV and WebM round every time to a millisecond, and a few lost pictures in a long clip are not a change.
    """
    gaps = [after - before for before, after in pairwise(sorted(times)) if after > before]
    if not gaps:
        return None
    middle = median_low(gaps)
    usual = [gap for gap in gaps if abs(gap - middle) <= max(TOLERANCE * middle, ROUNDING_S)]
    return len(usual) / sum(usual) if sum(usual) < (1 - IGNORED_SHARE) * sum(gaps) else None


def _states_one_rate(stream: Mapping[str, Any], container: str) -> bool:
    """Tell whether the header proves a constant rate. Only MP4 and MOV list the time of every picture there."""
    return "mp4" in container and "nb_frames" in stream and stream.get("r_frame_rate") == stream["avg_frame_rate"]


def changing_rate(file: Path, stream: Mapping[str, Any], container: str) -> float | None:
    """Return the usual rate of a clip with a changing one, and None for one rate or when the file does not tell.

    The times are read only when the header leaves a doubt. AVI files do not have the time of every picture.
    """
    if _states_one_rate(stream, container):
        return None
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time"]
    result = subprocess.run(
        [*command, "-of", "csv=p=0", *video_input(file)], capture_output=True, text=True, check=False
    )
    return None if "N/A" in result.stdout else usual_rate(map(float, _TIME.findall(result.stdout)))
