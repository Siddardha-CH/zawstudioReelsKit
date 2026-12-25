from __future__ import annotations

from pathlib import Path

CONTAINERS = ("mov", "matroska", "webm", "avi", "mpegts", "mpeg", "flv", "asf", "ogg", "mxf", "dv", "gif")
_SOUND = ("wav", "w64", "mp3", "aac", "flac", "aiff", "caf", "au", "ac3", "eac3", "dts", "amr", "ape", "tta", "wv")
SOUND_FORMATS = (*CONTAINERS, *_SOUND)
PICTURE_FORMATS = ("image2", "png_pipe", "apng", "jpeg_pipe", "webp_pipe", "gif", "bmp_pipe", "tiff_pipe", "mov")


def _input(file: Path, formats: tuple[str, ...]) -> list[str]:
    return ["-format_whitelist", ",".join(formats), "-protocol_whitelist", "file", "-i", str(file)]


def video_input(file: Path) -> list[str]:
    """Return the arguments with which ffmpeg and ffprobe open a video that came with a project.

    Playlists stay closed whatever their name is, because they make ffmpeg open any other file or a network folder.
    """
    return _input(file, CONTAINERS)


def sound_input(file: Path) -> list[str]:
    """Return the arguments that open a sound file, or the sound of a video, with the same limits."""
    return _input(file, SOUND_FORMATS)


def picture_input(file: Path) -> list[str]:
    """Return the arguments that open a picture, with the same limits. JPEG files need the format ``image2``."""
    return _input(file, PICTURE_FORMATS)
