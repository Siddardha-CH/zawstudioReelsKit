"""Encodes a finished film again in a smaller size, which takes seconds. Drawing its picture again can take minutes."""

from __future__ import annotations

import subprocess
from pathlib import Path

from reelskit import progress
from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import Quality, Size
from reelskit.delivery.runner import require_ffmpeg
from reelskit.delivery.video_input import video_input


def build_command(film: Path, out: Path, fps: int, size: Size, quality: Quality) -> list[str]:
    """Build the command. The sound is copied, so it stays as loud as in the film."""
    picture = f"{video_filter(size.width, size.height, 'lanczos')},{progress.FRAME_FILTER}"
    command = ["ffmpeg", "-v", "error", "-y", *video_input(film), "-map", "0:v:0", "-map", "0:a:0?"]
    command += ["-vf", picture, *video_arguments(fps, size, quality)]
    return [*command, "-c:a", "copy", "-movflags", "+faststart", str(out)]


def resize(film: Path, out: Path, fps: int, size: Size, quality: Quality) -> Path:
    require_ffmpeg()
    with replacing(out) as unfinished, progress.read_frames() as output:
        command = build_command(film, unfinished, fps, size, quality)
        result = subprocess.run(command, stdout=output, stderr=subprocess.PIPE, check=False)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    return out
