from __future__ import annotations

import html
import json
import subprocess
from base64 import b64encode
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from reelskit.delivery.encoding import video_filter
from reelskit.delivery.footage import Clip
from reelskit.delivery.output import replacing
from reelskit.delivery.video_input import video_input
from reelskit.standards import MAX_DURATION_S, MAX_NOTE_LENGTH, MAX_NOTES, REVIEW_PAGE_MEGABYTES, REVIEW_WIDTH

TEMPLATE = Path(__file__).parent / "review"
NOTES_VERSION = 1
SCENE_TEXT_LENGTH = 200
SOUND_KBPS = 96
BEST_PICTURE_KBPS = 2500
PAGE_WITHOUT_FILM_BYTES = 200_000
CONTAINER_SHARE = 0.02
LONGEST_FILM_S = MAX_DURATION_S + 1


@dataclass(frozen=True, slots=True)
class Part:
    """A scene, a caption or an equal step of the film. ``shown`` is a moment at which all of it can be seen."""

    number: int
    start: float
    end: float
    text: str
    shown: float


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    result: str
    ok: bool


@dataclass(frozen=True, slots=True)
class Review:
    """Everything the page shows next to the film. ``kind`` is the name of one part: scene, caption or part."""

    project: str
    film: str
    kind: str
    parts: tuple[Part, ...]
    checks: tuple[Check, ...]


def small_size(clip: Clip) -> tuple[int, int]:
    """Return the size of the film on the page. H.264 needs even numbers and a small film is never enlarged."""
    short, long = sorted((clip.width, clip.height))
    half = max(min(REVIEW_WIDTH, short) // 2, 1)
    sides = half * 2, max(round(half * long / short), 1) * 2
    return sides if clip.width <= clip.height else sides[::-1]


def picture_kbps(duration: float) -> int:
    """Return the highest picture bitrate that keeps the whole page below its limit.

    Base64 turns 3 bytes into 4. The encoder may exceed the bitrate for one second, the length of its buffer.
    """
    film_bytes = (REVIEW_PAGE_MEGABYTES * 1e6 - PAGE_WITHOUT_FILM_BYTES) * 3 / 4
    kilobits = film_bytes * 8 / 1000 * (1 - CONTAINER_SHARE) - SOUND_KBPS * duration
    return min(BEST_PICTURE_KBPS, int(kilobits / (duration + 1)))


def _encode(film: Path, clip: Clip, out: Path) -> None:
    """Save a small copy without the metadata of the original. A keyframe every second makes a jump quick."""
    kbps = picture_kbps(clip.duration)
    command = [
        *("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *video_input(film)),
        *("-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1"),
        *("-vf", video_filter(*small_size(clip)), "-c:v", "libx264", "-preset", "medium", "-crf", "24"),
        *("-maxrate", f"{kbps}k", "-bufsize", f"{kbps}k", "-force_key_frames", "expr:gte(t,n_forced)"),
        *("-c:a", "aac", "-b:a", f"{SOUND_KBPS}k", "-ac", "2", "-movflags", "+faststart", str(out)),
    ]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg cannot make the small film for the page: {result.stderr[-400:].strip()}")


def _data(review: Review) -> str:
    """Return JSON that cannot end the element it stands in, whatever the project calls its scenes."""
    more = {"version": NOTES_VERSION, "file": f"{review.project}.notes.json", "max_notes": MAX_NOTES}
    text = json.dumps(asdict(review) | more)
    for char in "<>&":
        text = text.replace(char, f"\\u{ord(char):04x}")
    return text


def _policy(script: str, style: str) -> str:
    """Allow this script, this style and the film inside the page. Every other source and connection is refused."""
    code, look = (f"'sha256-{b64encode(sha256(part.encode()).digest()).decode()}'" for part in (script, style))
    rules = ("default-src 'none'", f"script-src {code}", f"style-src {look}", "media-src blob:")
    return "; ".join((*rules, "base-uri 'none'", "form-action 'none'"))


def _size_note(clip: Clip) -> str:
    size = small_size(clip)
    if size == (clip.width, clip.height):
        return ""
    sizes = f"{size[0]} x {size[1]} instead of {clip.width} x {clip.height}"
    return f"This is a small copy of the film, {sizes}, so it is less sharp."


def build(review: Review, clip: Clip, film: bytes) -> str:
    """Return the page with the film, its style and its script inside."""
    page, style, script = ((TEMPLATE / name).read_text("utf-8") for name in ("page.html", "page.css", "page.js"))
    style = f":root {{\n  --film-shape: {clip.width / clip.height:.6g};\n}}\n\n{style}"
    return Template(page).substitute(
        policy=html.escape(_policy(script, style), quote=False),
        project=html.escape(review.project),
        size_note=html.escape(_size_note(clip)),
        max_length=MAX_NOTE_LENGTH,
        style=style,
        script=script,
        data=_data(review),
        film=b64encode(film).decode(),
    )


def save(review: Review, film: Path, clip: Clip, out: Path) -> None:
    with TemporaryDirectory(prefix="reels-review-") as temporary:
        small = Path(temporary) / "film.mp4"
        _encode(film, clip, small)
        page = build(review, clip, small.read_bytes())
    with replacing(out) as unfinished:
        unfinished.write_text(page, encoding="utf-8", newline="\n")
