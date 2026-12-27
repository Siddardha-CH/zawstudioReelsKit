from __future__ import annotations

import subprocess
from pathlib import Path

from reelskit.delivery.file_type import refuse_folder

FORMATS = {".png": (), ".jpg": ("-q:v", "2", "-pix_fmt", "yuvj444p"), ".jpeg": ("-q:v", "2", "-pix_fmt", "yuvj444p")}
GRID_CROP = "crop='min(iw,ih*3/4)':'min(ih,iw*4/3)'"


def require_format(out: Path) -> None:
    refuse_folder(out, FORMATS)
    if out.suffix.lower() not in FORMATS:
        raise ValueError(f"cannot save a cover as '{out.name}', choose a {', '.join(FORMATS)} file")


def grid_file(out: Path) -> Path:
    return out.with_name(f"{out.stem}.grid{out.suffix}")


def export(picture: Path, out: Path, *, grid: bool = False) -> Path:
    """Save a lossless picture as PNG or JPEG. ``grid`` keeps only the centered 3:4 part shown in a profile grid."""
    require_format(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-v", "error", "-y", "-i", str(picture), *(("-vf", GRID_CROP) if grid else ())]
    command += [*FORMATS[out.suffix.lower()], "-frames:v", "1", "-update", "1", str(out)]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    return out
