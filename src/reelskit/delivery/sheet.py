from __future__ import annotations

import math

from reelskit.delivery.profiles import Zones
from reelskit.standards import SAFE_MARGIN

ZONE_COLOR = "color=red@0.35:t=fill"


def _zone_filter(zones: Zones) -> str:
    """Shade the zones that an app covers and the side margins."""
    side = f"y={zones.top}:w={SAFE_MARGIN}:h=ih-{zones.top + zones.bottom}"
    boxes = (
        f"x=0:y=0:w=iw:h={zones.top}",
        f"x=0:y=ih-{zones.bottom}:w=iw:h={zones.bottom}",
        f"x=0:{side}",
        f"x=iw-{SAFE_MARGIN}:{side}",
    )
    return "format=yuv444p," + "".join(f"drawbox={box}:{ZONE_COLOR}," for box in boxes)


def sheet_filter(count: int, zones: Zones | None = None, columns: int = 6, strip: str = "") -> str:
    """Tile pictures of the layout size into one review image, with ``zones`` shaded. Every engine shares its look.

    ``strip`` holds filters that add notes under every picture.
    """
    shade = _zone_filter(zones) if zones else ""
    picture = f"{shade}scale=360:-2,{strip}," if strip else f"{shade}scale=360:-2,"
    return f"{picture}tile={columns}x{math.ceil(count / columns)}:padding=8"
