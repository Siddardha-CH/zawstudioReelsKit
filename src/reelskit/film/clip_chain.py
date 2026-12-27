"""The treatment of a video clip is one ordered chain of filters, and both engines build their clips with it.

A new treatment needs a field of ``ClipChain`` at its place in the order and a function here that returns its filters.
Then each engine fills the field, and a clip that does not ask for the treatment leaves it empty.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import astuple, dataclass
from itertools import chain

from reelskit.standards import HDR_PEAK_NITS, HDR_WHITE_NITS

type Filters = Sequence[str]

HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})


@dataclass(frozen=True, slots=True)
class ClipChain:
    """Filters of one clip. The order of the fields is the order of the work.

    ``frame_rate`` picks the picture of every film frame by its time stamp, so all later steps get a constant rate, also
    from a phone that records a changing one. ``colors`` gives BT.709, and ``fit`` the size in the film.
    """

    frame_rate: Filters
    colors: Filters = ()
    fit: Filters = ()

    def __str__(self) -> str:
        return ",".join(chain.from_iterable(astuple(self)))


def to_bt709(*, is_hdr: bool) -> list[str]:
    """Convert HDR or wide colors to RGB with BT.709 colors. Tone mapping darkens only the highlights of HDR."""
    linear = ["format=yuv444p10le", f"zscale=t=linear:npl={HDR_WHITE_NITS}", "format=gbrpf32le", "zscale=p=bt709"]
    mapping = [f"tonemap=mobius:peak={HDR_PEAK_NITS / HDR_WHITE_NITS:.4f}"] if is_hdr else []
    return [*linear, *mapping, "zscale=t=bt709:r=full", "format=gbrp"]
