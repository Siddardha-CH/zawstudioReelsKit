from __future__ import annotations

from reelskit.delivery.profiles import Quality, Size

KEYFRAME_INTERVAL_S = 2
COLOR_TAGS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"


def video_filter(width: int, height: int, scaling: str = "") -> str:
    """Resize, convert to limited range BT.709 and tag the frames, so that a hex color looks the same in every engine.

    The tags are set on the frames, because ffmpeg 8 ignores the encoder options for primaries and transfer.
    """
    flags = f":flags={scaling}" if scaling else ""
    return f"scale={width}:{height}:out_color_matrix=bt709:out_range=tv{flags},format=yuv420p,{COLOR_TAGS}"


def video_arguments(fps: float, size: Size, quality: Quality) -> list[str]:
    """Encoder settings shared by all engines: H.264 with a bitrate cap and closed two-second groups of pictures.

    ffmpeg reports a film without a single frame as an error, not as a success.
    """
    return [
        *("-abort_on", "empty_output"),
        *("-c:v", "libx264", "-preset", quality.preset, "-crf", str(quality.crf)),
        *("-maxrate", f"{size.peak_mbps}M", "-bufsize", f"{size.peak_mbps * 2}M"),
        *("-pix_fmt", "yuv420p", "-g", str(round(fps * KEYFRAME_INTERVAL_S)), "-flags", "+cgop", "-r", str(fps)),
    ]
