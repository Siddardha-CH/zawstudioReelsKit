from __future__ import annotations

from reelskit.delivery.profiles import Quality, Size

KEYFRAME_INTERVAL_S = 2


def video_arguments(fps: int, size: Size, quality: Quality) -> list[str]:
    """Encoder settings shared by all engines: H.264 with a bitrate cap and closed two-second groups of pictures.

    ffmpeg reports a film without a single frame as an error, not as a success.
    """
    return [
        *("-abort_on", "empty_output"),
        *("-c:v", "libx264", "-preset", quality.preset, "-crf", str(quality.crf)),
        *("-maxrate", f"{size.peak_mbps}M", "-bufsize", f"{size.peak_mbps * 2}M"),
        *("-pix_fmt", "yuv420p", "-g", str(fps * KEYFRAME_INTERVAL_S), "-flags", "+cgop", "-r", str(fps)),
    ]
