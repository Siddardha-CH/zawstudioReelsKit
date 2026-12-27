"""Shape, content, platform, size and quality choices offered to the user."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from math import ceil

from reelskit.standards import LAYOUT_SIZE, LOUDNESS_TOLERANCE_LU, SAFE_MARGIN

AUTO = "auto"


@dataclass(frozen=True, slots=True)
class Ratio:
    """Shape of a film. The width and height are its layout, in which positions are written and checked."""

    name: str
    width: int
    height: int

    @property
    def layout(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def file_part(self) -> str:
        """Return the ratio for the name of a file, because Windows allows no colon there."""
        return self.name.replace(":", "x")


@dataclass(frozen=True, slots=True)
class Content:
    """Kind of film. ``rendered`` marks motion that is drawn, so footage does not limit its frame rate."""

    name: str
    smooth: bool
    reason: str
    rendered: bool = False


@dataclass(frozen=True, slots=True)
class Size:
    """Output size. ``peak_mbps`` caps the bitrate so that platforms accept the file.

    ``SIZES`` holds the vertical sizes, and ``shaped`` turns one into the same sharpness for another ratio.
    """

    name: str
    width: int
    height: int
    peak_mbps: int

    @property
    def scale(self) -> float:
        return min(self.width, self.height) / min(LAYOUT_SIZE)

    def shaped(self, ratio: Ratio) -> Size:
        scale = self.scale
        return replace(self, width=round(ratio.width * scale), height=round(ratio.height * scale))

    def __str__(self) -> str:
        return f"{self.name} ({self.width} x {self.height})"


@dataclass(frozen=True, slots=True)
class Quality:
    """Encoder effort. ``blur_step_ms`` is the time between motion blur samples, or None for no blur."""

    name: str
    crf: int
    preset: str
    blur_step_ms: float | None
    purpose: str

    def samples(self, fps: int, shutter: float) -> int:
        """Samples per frame that keep the same blur density at every frame rate."""
        if self.blur_step_ms is None:
            return 1
        return max(1, ceil(round(1000 * shutter / fps / self.blur_step_ms, 6)))


@dataclass(frozen=True, slots=True)
class Zones:
    """Pixels at the top and bottom of the layout that a platform covers with its own interface."""

    top: int
    bottom: int


@dataclass(frozen=True, slots=True)
class Platform:
    """Upload limits, covered zones and loudness of a platform. ``None`` means that its documentation names no number.

    ``tolerance_lu`` is how far a finished film may be from the loudness target of its project.
    """

    name: str
    max_width: int | None
    max_mbps: int | None
    max_megabytes: int | None
    prefers_4k: bool
    zones: Zones
    note: str
    target_lufs: float | None = None
    tolerance_lu: float = LOUDNESS_TOLERANCE_LU

    def zones_for(self, ratio: Ratio) -> Zones:
        """Return the covered parts of a film of another shape. ``zones`` belongs to a film that fills the phone.

        Another film is as wide as the phone and stands in the middle of its height, so the interface reaches less of
        it. The safe margin stays free on every side.
        """
        if ratio == VERTICAL:
            return self.zones
        zoom = ratio.width / VERTICAL.width
        beside = (VERTICAL.height - ratio.height / zoom) / 2
        top, bottom = (max(SAFE_MARGIN, ceil((zone - beside) * zoom)) for zone in (self.zones.top, self.zones.bottom))
        return Zones(top, bottom)

    def conflicts(self, size: Size) -> list[str]:
        """Return the reasons why the platform would refuse this output size."""
        found: list[str] = []
        if self.max_width is not None and size.width > self.max_width:
            found.append(f"{size.name} is {size.width} px wide, the limit for {self.name} is {self.max_width} px")
        if self.max_mbps is not None and size.peak_mbps > self.max_mbps:
            found.append(
                f"{size.name} peaks at {size.peak_mbps} Mbps, the limit for {self.name} is {self.max_mbps} Mbps"
            )
        return found


CONTENT = {
    item.name: item
    for item in (
        Content("gaming", True, "fast action and camera turns stay readable"),
        Content("sport", True, "fast bodies and balls leave smaller gaps between frames"),
        Content("screen-recording", True, "the cursor and scrolling look the way they do on a real screen"),
        Content("fast-graphics", True, "quick text and shapes move in smaller steps", rendered=True),
        Content("brand", False, "calm, cinematic motion suits an advert better than a video game look"),
        Content("talking-head", False, "a speaking person moves little, so extra frames add only file size"),
        Content("cinematic", False, "motion blur between frames gives the film look"),
        Content("slideshow", False, "still photos and text gain nothing from extra frames"),
    )
}

RATIOS = {
    item.name: item
    for item in (
        Ratio("9:16", *LAYOUT_SIZE),
        Ratio("4:5", 1080, 1350),
        Ratio("1:1", 1080, 1080),
        Ratio("16:9", 1920, 1080),
    )
}
VERTICAL = RATIOS["9:16"]

SIZES = {
    item.name: item
    for item in (Size("720p", 720, 1280, 12), Size("1080p", *LAYOUT_SIZE, 25), Size("4k", 2160, 3840, 68))
}

QUALITIES = {
    item.name: item
    for item in (
        Quality("draft", 23, "veryfast", None, "quick preview without motion blur, 720p unless you choose a size"),
        Quality("standard", 16, "slow", 1000 / 960, "publishing"),
        Quality("master", 12, "slower", 1000 / 1440, "archive copy with the densest motion blur, slow to render"),
    )
}

PLATFORMS = {
    item.name: item
    for item in (
        Platform("all", 1920, 25, 300, False, Zones(288, 672), "Instagram rejects files wider than 1920 px"),
        Platform("instagram", 1920, 25, 300, False, Zones(269, 672), "Instagram rejects files wider than 1920 px"),
        Platform(
            "tiktok",
            4096,
            None,
            4000,
            False,
            Zones(240, 660),
            "the TikTok upload rules accept 4K but do not mention 4K playback",
        ),
        Platform("youtube", None, None, None, True, Zones(288, 672), "YouTube recommends bitrates for 4K uploads"),
    )
}


def pick[T](options: Mapping[str, T], name: str, label: str) -> T:
    if name not in options:
        raise ValueError(f"unknown {label} '{name}'. Available: {', '.join(options)}")
    return options[name]


def ratio_of(width: float, height: float) -> Ratio | None:
    """Return the ratio of a picture of any size, or None for a shape that the kit does not render."""
    return next((ratio for ratio in RATIOS.values() if width * ratio.height == height * ratio.width), None)


def parse_size(value: object, label: str = "size") -> Size | None:
    """Read a size from a name or a ``[width, height]`` pair. ``auto`` gives None."""
    if isinstance(value, list):
        for size in SIZES.values():
            if value == [size.width, size.height]:
                return size
    return pick({AUTO: None, **SIZES}, str(value), label)
