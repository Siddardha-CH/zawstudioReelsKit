"""The treatment of a video clip is one ordered chain of filters, and both engines build their clips with it.

A new treatment needs a field of ``ClipChain`` at its place in the order and a function here that returns its filters.
Then each engine fills the field, and a clip that does not ask for the treatment leaves it empty.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import astuple, dataclass
from itertools import chain
from typing import Any

from reelskit.delivery.footage import HDR_TRANSFERS
from reelskit.film import libplacebo
from reelskit.standards import HD_MIN_WIDTH, HDR_KEPT_SHARE, HDR_PEAK_NITS, HDR_WHITE_NITS, SD_MAX_LINES

type Filters = Sequence[str]

WIDE_PRIMARIES = frozenset({"bt2020", "smpte431", "smpte432"})
COLOR_ENTRIES = "color_space,color_primaries,color_transfer"
_UNSTATED = frozenset({"unknown", "unspecified", "reserved"})


@dataclass(frozen=True, slots=True, kw_only=True)
class VideoColors:
    """Color tags of a video. A tag is None when the file does not state it."""

    matrix: str | None = None
    primaries: str | None = None
    transfer: str | None = None

    @property
    def is_hdr(self) -> bool:
        return self.transfer in HDR_TRANSFERS

    @property
    def has_wide_colors(self) -> bool:
        return self.is_hdr or self.primaries in WIDE_PRIMARIES


@dataclass(frozen=True, slots=True)
class ClipChain:
    """Filters of one clip. The order of the fields is the order of the work.

    ``frame_rate`` picks the picture of every film frame by its time stamp, so all later steps get a constant rate, also
    from a phone that records a changing one. ``colors`` gives BT.709, ``stabilize`` moves each picture against the
    shake, and ``fit`` gives the size in the film.
    """

    frame_rate: Filters
    colors: Filters = ()
    stabilize: Filters = ()
    fit: Filters = ()

    def __str__(self) -> str:
        return ",".join(chain.from_iterable(astuple(self)))


def stated_colors(stream: Mapping[str, Any]) -> dict[str, str | None]:
    """Return the fields of ``VideoColors`` from the answer of ffprobe to ``COLOR_ENTRIES``."""
    names = {"matrix": "color_space", "primaries": "color_primaries", "transfer": "color_transfer"}
    tags = {field: stream.get(name) for field, name in names.items()}
    return {field: None if tag in _UNSTATED else tag for field, tag in tags.items()}


def missing_tags(colors: VideoColors, size: tuple[int, int]) -> list[str]:
    """Add the tags that a file leaves out, as players do: BT.2020 for HDR, BT.601 for a small picture, else BT.709."""
    wide = colors.is_hdr or colors.primaries == "bt2020"
    lines, width = sorted(size)
    small = lines <= SD_MAX_LINES and width < HD_MIN_WIDTH
    guesses = (
        ("colorspace", colors.matrix, "bt2020nc" if wide else "smpte170m" if small else "bt709"),
        ("color_primaries", colors.primaries, "bt2020" if wide else "bt709"),
        ("color_trc", colors.transfer, "bt709"),
    )
    missing = [f"{name}={guess}" for name, tag, guess in guesses if tag is None]
    return [f"setparams={':'.join(missing)}"] if missing else []


def to_bt709(colors: VideoColors) -> list[str]:
    """Convert HDR or wide colors to BT.709, and leave a normal video as it is.

    Tone mapping darkens only the highlights of HDR. HLG needs the slow ``agamma=0``, because the fast way works on each
    of the three colors alone, and that changes the hue. ``desat=0`` is needed because ffmpeg 8 desaturates in another
    way than ffmpeg 6, so a clip would change its colors.
    """
    if not colors.has_wide_colors:
        return []
    if colors.is_hdr and libplacebo.is_usable():
        return libplacebo.to_bt709()
    exact = ":agamma=0" if colors.transfer == "arib-std-b67" else ""
    linear = ["format=yuv444p10le", f"zscale=t=linear:npl={HDR_WHITE_NITS}{exact}", "format=gbrpf32le"]
    peak = HDR_PEAK_NITS / HDR_WHITE_NITS
    mapping = [f"tonemap=mobius:param={HDR_KEPT_SHARE}:desat=0:peak={peak:.4f}"] if colors.is_hdr else []
    return [*linear, "zscale=p=bt709", *mapping, "zscale=t=bt709:r=full", "format=gbrp"]
