"""The sound of a video follows its time stamps, so it stays in step with the picture.

The camera and the microphone of a phone have two clocks, which drift apart, and a cut without a new encode can let the
sound start later than the picture.
"""

from __future__ import annotations

from pathlib import Path

from reelskit.delivery.footage import VIDEO_SUFFIXES

IN_PLACE = "aresample=48000:async=1000:first_pts=0"


def in_place(file: Path) -> list[str]:
    """Return the filter that comes before every cut of a track. Music without a picture needs none."""
    return [IN_PLACE] if file.suffix.lower() in VIDEO_SUFFIXES else []
