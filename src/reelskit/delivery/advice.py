from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from reelskit.delivery.footage import Clip
from reelskit.delivery.profiles import SIZES, VERTICAL, Content, Platform, Ratio, Size

SMOOTH_FPS = 47
RATE_FAMILIES = ((30, 60), (25, 50), (24, 24))
RATE_TOLERANCE = 0.03


@dataclass(frozen=True, slots=True)
class Advice:
    """Recommended settings. ``warnings`` are about the clips in use, ``footage_warnings`` name those left out."""

    fps: int
    size: Size
    fps_reason: str
    size_reason: str
    warnings: tuple[str, ...] = ()
    footage_warnings: tuple[str, ...] = ()


def _mismatch(fps: float, base: int) -> float:
    multiple = fps / base
    return abs(multiple - max(1, round(multiple)))


def _clip_family(clip: Clip) -> tuple[int, int]:
    for fps in (clip.real_fps, clip.fps):
        family = min(RATE_FAMILIES, key=lambda rates: _mismatch(fps, rates[0]))
        if _mismatch(fps, family[0]) <= RATE_TOLERANCE:
            return family
    return RATE_FAMILIES[0]


def _family(clips: Sequence[Clip]) -> tuple[int, int]:
    """Return the calm and smooth rates that divide evenly into most of the footage."""
    seconds = dict.fromkeys(RATE_FAMILIES, 0.0)
    for clip in clips:
        seconds[_clip_family(clip)] += clip.duration
    return max(seconds, key=lambda family: seconds[family])


def _advise_fps(content: Content | None, clips: Sequence[Clip]) -> tuple[int, str]:
    calm, smooth = _family(clips)
    fast = sum(clip.duration for clip in clips if clip.real_fps >= SMOOTH_FPS)
    has_fast_footage = bool(clips) and fast * 2 >= sum(clip.duration for clip in clips)
    if content is None:
        if has_fast_footage:
            return smooth, "most of the footage was recorded with that many real frames"
        if clips:
            return calm, "it matches the footage, and no content type asks for more"
        return calm, "it is the safe choice for most reels. Set `content` in reel.json for a better match"
    if not content.smooth:
        return calm, content.reason
    if clips and not has_fast_footage and not content.rendered:
        return calm, f"{content.name} is best at {smooth} fps, but the footage has too few real frames"
    return smooth, content.reason


def _crop_name(ratio: Ratio) -> str:
    return "vertical" if ratio == VERTICAL else ratio.name


def _advise_size(platform: Platform, clips: Sequence[Clip], ratio: Ratio) -> tuple[Size, str]:
    if platform.best_size:
        return SIZES[platform.best_size].shaped(ratio), platform.note
    full_hd, ultra_hd = (SIZES[name].shaped(ratio) for name in ("1080p", "4k"))
    sharp = bool(clips) and all(clip.cropped_width(ratio) >= ultra_hd.width for clip in clips)
    if sharp and platform.prefers_4k:
        return ultra_hd, f"all footage is sharp enough and {platform.note}"
    if sharp:
        return full_hd, f"the footage could fill 4K, but {platform.note}"
    if clips:
        return full_hd, f"the footage has no detail for 4K after a {_crop_name(ratio)} crop"
    return full_hd, "it is sharp on a phone and every platform accepts it"


def _warnings(clips: Sequence[Clip], ratio: Ratio, needed: int) -> list[str]:
    found: list[str] = []
    for clip in clips:
        if clip.changing_fps is not None:
            found.append(
                f"{clip.name}: its frame rate changes around {clip.changing_fps:.0f} fps, "
                "so the render converts it to the fps of the film and keeps the sound in place"
            )
        if clip.is_hdr:
            found.append(f"{clip.name} is HDR, it will be converted to the normal colors of the film")
        if clip.repeats_frames:
            found.append(f"{clip.name}: saved as {clip.fps:.0f} fps, but shows about {clip.real_fps:.0f} new frames/s")
        if (width := clip.cropped_width(ratio)) < needed:
            crop = f"a full-screen {_crop_name(ratio)} crop"
            found.append(f"{clip.name}: {crop} is enlarged {needed / width:.1f} times and looks soft")
    return found


def advise(content: Content | None, platform: Platform, clips: Sequence[Clip], ratio: Ratio = VERTICAL) -> Advice:
    """Recommend a frame rate and a size, with reasons, from the content, the platform and the footage."""
    fps, fps_reason = _advise_fps(content, clips)
    size, size_reason = _advise_size(platform, clips, ratio)
    return Advice(fps, size, fps_reason, size_reason, tuple(_warnings(clips, ratio, size.width)))
