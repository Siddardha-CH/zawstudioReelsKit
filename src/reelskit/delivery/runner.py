from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH. Install it and try again.")


def run_ffmpeg(*arguments: str | Path, data: bytes = b"", folder: Path | None = None) -> bytes:
    """Run ffmpeg in ``folder`` with ``data`` as its input and return what it writes to the standard output."""
    require_ffmpeg()
    command = ["ffmpeg", "-v", "error", "-y", *map(str, arguments)]
    result = subprocess.run(command, input=data, cwd=folder, capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    return result.stdout
