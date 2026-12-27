"""Convert HDR with libplacebo, which keeps more detail in the highlights than the filter ``tonemap``.

Few builds of ffmpeg have it, and it needs a graphics driver with Vulkan, so a small conversion shows whether it works.
"""

from __future__ import annotations

import subprocess
from functools import cache

from reelskit.standards import HDR_PEAK_NITS

CHECK_S = 20
OPTIONS = {
    "colorspace": "bt709",
    "color_primaries": "bt709",
    "color_trc": "bt709",
    "range": "tv",
    "format": "yuv444p10",
    "peak_detect": 0,
    "tonemapping": "mobius",
    "tonemapping_param": 0.5,
    "gamut_mode": "relative",
}


def to_bt709() -> list[str]:
    """Convert HDR to BT.709 with the same result in every render, cover and preview.

    The clip loses the metadata of the phone and becomes HLG, so every clip has the same peak. The measurement of the
    peak is off, because it depends on the frame where the reading starts. With the tone mapping parameter of 0.5 white
    is about as bright as after ``tonemap``. Other settings made it darker than the white of a normal clip.
    """
    options = ":".join(f"{name}={value}" for name, value in OPTIONS.items())
    return ["sidedata=mode=delete", f"zscale=t=arib-std-b67:npl={HDR_PEAK_NITS}:agamma=0", f"libplacebo={options}"]


@cache
def is_usable() -> bool:
    """Convert one small HDR picture with the real filters."""
    tags = "setparams=range=tv:colorspace=bt2020nc:color_primaries=bt2020:color_trc=smpte2084"
    picture = ["-f", "lavfi", "-i", "color=gray:size=64x64,format=yuv420p10le"]
    filters = ",".join([tags, *to_bt709()])
    command = ["ffmpeg", "-v", "error", *picture, "-frames:v", "1", "-vf", filters, "-f", "null", "-"]
    try:
        return subprocess.run(command, capture_output=True, check=False, timeout=CHECK_S).returncode == 0
    except OSError, subprocess.TimeoutExpired:
        return False
