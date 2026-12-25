from __future__ import annotations

from pathlib import Path

CONTAINERS = ("mov", "matroska", "webm", "avi", "mpegts", "mpeg", "flv", "asf", "ogg", "mxf", "dv", "gif")


def video_input(file: Path) -> list[str]:
    """Return the arguments with which ffmpeg and ffprobe open a video that came with a project.

    Playlists stay closed whatever their name is, because they make ffmpeg open any other file or a network folder.
    """
    return ["-format_whitelist", ",".join(CONTAINERS), "-protocol_whitelist", "file", "-i", str(file)]
