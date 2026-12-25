"""Short looped GIF, WebP and APNG files that stay below a size limit."""

from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from reelskit.delivery.file_type import refuse_folder
from reelskit.delivery.timing import Span, choose_span
from reelskit.delivery.video_input import video_input
from reelskit.standards import PREVIEW_IMAGE_MB, PREVIEW_IMAGE_S

WIDTHS = (540, 450, 360, 270)
GIF_RATES = (Fraction(25), Fraction(20), Fraction(25, 2), Fraction(10))
SMOOTHEST_RATE = 30
SLOWEST_RATE = 10
MAX_TRIES = 5
HEADROOM = 0.95
STOP_AT_LIMITS = 20
LARGEST_FILE = 1e18
WIDTH_EXPONENT = 1.5
SRGB = "setparams=range=pc:colorspace=gbr:color_primaries=bt709:color_trc=iec61966-2-1"


@dataclass(frozen=True, slots=True)
class Detail:
    """Color depth or quality. ``weight`` is the usual file size compared with the best step of the format."""

    name: str
    weight: float
    colors: int | None = None
    arguments: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Format:
    """Animated picture format. The first of its encoders that ffmpeg has is used.

    An APNG holds counted colors as RGBA too. For other pixels ffmpeg clears the changed part of a picture to its first
    color, but browsers clear it to transparent, so they would show holes.
    """

    name: str
    endings: tuple[str, ...]
    encoders: tuple[str, ...]
    pixels: str
    arguments: tuple[str, ...]
    details: tuple[Detail, ...]


@dataclass(frozen=True, slots=True)
class Request:
    """What the user wants. ``limit`` is in bytes, and None leaves the width or the frame rate to the search."""

    format: Format
    limit: float
    width: int | None = None
    fps: Fraction | None = None

    @property
    def stop(self) -> int:
        """Return the size in bytes at which a try ends early.

        It is so far above the limit that no other try could be expected to fit, so the search goes on as it would with
        the whole file. A small limit gets the size for the usual one, because the user learns the real size then.
        """
        return int(min(STOP_AT_LIMITS * max(self.limit, PREVIEW_IMAGE_MB * 1e6), LARGEST_FILE))


@dataclass(frozen=True, slots=True)
class Source:
    """Part of a film and the file that shows it. ``offset`` is the second at which the part begins in this file."""

    file: Path
    width: int
    height: int
    fps: Fraction
    part: Span
    offset: float

    def picture_height(self, width: int) -> int:
        return round(width * self.height / self.width)


@dataclass(frozen=True, slots=True)
class Recipe:
    """Settings of one try."""

    fps: Fraction
    width: int
    detail: Detail

    @property
    def weight(self) -> float:
        """Relative file size. The constants were measured on short films with text, shapes and footage."""
        return float(self.fps) * math.pow(self.width, WIDTH_EXPONENT) * self.detail.weight

    def reductions(self, first: Recipe) -> list[str]:
        """Name what is lower here than in the first try."""
        changes = (
            (f"frame rate from {rate_name(first.fps)} to {rate_name(self.fps)} fps", self.fps != first.fps),
            (f"width from {first.width} to {self.width} px", self.width != first.width),
            (f"detail from {first.detail.name} to {self.detail.name}", self.detail != first.detail),
        )
        return [text for text, changed in changes if changed]


@dataclass(frozen=True, slots=True)
class Result:
    """Recipe with the size in bytes that it gave."""

    recipe: Recipe
    size: int

    def expected(self, other: Recipe) -> float:
        return self.size * other.weight / self.recipe.weight


FORMATS = {
    item.name: item
    for item in (
        Format(
            "gif",
            (".gif",),
            ("gif",),
            "pal8",
            ("-loop", "0", "-f", "gif"),
            (Detail("256 colors", 1, 256), Detail("128 colors", 0.85, 128)),
        ),
        Format(
            "webp",
            (".webp",),
            ("libwebp_anim", "libwebp"),
            "bgra",
            ("-loop", "0", "-f", "webp"),
            (
                Detail("quality 80", 1, arguments=("-q:v", "80")),
                Detail("quality 65", 0.8, arguments=("-q:v", "65")),
                Detail("quality 50", 0.7, arguments=("-q:v", "50")),
            ),
        ),
        Format(
            "apng",
            (".png", ".apng"),
            ("apng",),
            "rgba",
            ("-plays", "0", "-f", "apng"),
            (
                Detail("full color", 1, arguments=("-pred", "mixed")),
                Detail("256 colors", 0.55, 256, ("-pred", "none")),
                Detail("128 colors", 0.47, 128, ("-pred", "none")),
            ),
        ),
    )
}


def rate_name(fps: Fraction) -> str:
    return f"{float(fps):.4g}"


def require_ending(kind: Format, out: Path) -> None:
    refuse_folder(out, kind.endings)
    if out.suffix.lower() not in kind.endings:
        raise ValueError(f"--out must end with {' or '.join(kind.endings)} for {kind.name}, not '{out.name}'")


def find_encoder(kind: Format) -> str:
    """Return the encoder of this ffmpeg for the format. WebP needs a library that some builds leave out."""
    if missing := [program for program in ("ffmpeg", "ffprobe") if shutil.which(program) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH: `reels doctor` shows how to install ffmpeg")
    for name in kind.encoders:
        command = ["ffmpeg", "-v", "error", "-h", f"encoder={name}"]
        if f"Encoder {name} ".encode() in subprocess.run(command, capture_output=True, check=False).stdout:
            return name
    others = " or ".join(f"--format {name}" for name in FORMATS if name != kind.name)
    raise RuntimeError(
        f"this ffmpeg has no {kind.encoders[-1]} encoder, so it cannot save {kind.name}: "
        f"use {others}, or install an ffmpeg build that has it"
    )


def choose_part(start: float | None, end: float | None, duration: float, fps: int) -> Span:
    """Return the wanted part. One missing moment gives a part of the usual length, and two give the first seconds."""
    if start is None:
        start = 0 if end is None else max(0, end - PREVIEW_IMAGE_S)
    if end is None and start < duration:
        end = min(start + PREVIEW_IMAGE_S, duration)
    return choose_span(start, end, duration, fps)


def _rates(kind: Format, source: Fraction) -> list[Fraction]:
    """Return the frame rates to try. GIF counts in hundredths of a second, the others skip frames evenly."""
    if kind.name == "gif":
        return [rate for rate in GIF_RATES if rate <= source] or [GIF_RATES[-1]]
    steps = (source / step for step in range(1, int(source) + 1))
    return [rate for rate in steps if SLOWEST_RATE <= rate <= SMOOTHEST_RATE] or [source]


def _require_rate(kind: Format, fps: Fraction, source: Fraction) -> None:
    if kind.name == "gif" and (100 / fps).denominator != 1:
        choices = ", ".join(map(rate_name, _rates(kind, source)))
        raise ValueError(
            f"a GIF cannot play at {rate_name(fps)} fps, because it counts time in hundredths of a second: "
            f"choose --fps {choices}"
        )
    if fps > source:
        raise ValueError(f"--fps {rate_name(fps)} is too high: choose {rate_name(source)} or less, as in the film")


def plan(request: Request, source: Source) -> list[Recipe]:
    """List the settings from the best to the smallest file: fewer frames first, then a smaller picture, then detail.

    A width or a frame rate chosen by the user is the same in every recipe.
    """
    kind, width, fps = request.format, request.width, request.fps
    if width is not None and width > source.width:
        raise ValueError(f"--width {width} is too large: choose {source.width} or less, as in the film")
    if fps is not None:
        _require_rate(kind, fps, source.fps)
    rates = _rates(kind, source.fps) if fps is None else [fps]
    if source.part.duration * rates[-1] < 2:
        few = f"{source.part.duration:.2g} s holds fewer than two pictures at {rate_name(rates[-1])} fps"
        raise ValueError(f"{few}, choose {float(2 / rates[-1]):g} s or more")
    fitting = [item for item in WIDTHS if item <= source.width] or [source.width]
    widths = fitting if width is None else [width]
    return [
        *(Recipe(rate, widths[0], kind.details[0]) for rate in rates),
        *(Recipe(rates[-1], item, kind.details[0]) for item in widths[1:]),
        *(Recipe(rates[-1], widths[-1], detail) for detail in kind.details[1:]),
    ]


def search(recipes: Sequence[Recipe], weigh: Callable[[Recipe], int], limit: float) -> Result:
    """Find the best recipe within the limit in a few tries, each one chosen from the size of the last file.

    When none fits, the result is the smallest try. The last recipe is always one of them.
    """
    left, recipe = list(recipes), recipes[0]
    best: Result | None = None
    tries: list[Result] = []
    for number in range(1, MAX_TRIES + 1):
        result = Result(recipe, weigh(recipe))
        tries.append(result)
        position = left.index(recipe)
        if result.size <= limit:
            best, left = result, left[:position]
        else:
            left = left[position + 1 :]
        likely = [item for item in left if result.expected(item) <= HEADROOM * limit]
        if best is None and number == MAX_TRIES - 1:
            likely = left[-1:]
        if not left or (best and not likely):
            break
        recipe = likely[0] if likely else left[-1]
    return best or min(reversed(tries), key=lambda item: item.size)


def _run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")


def _picture_filter(source: Source, recipe: Recipe) -> str:
    """Turn BT.709 video into RGB pictures that show what the film shows at the same moment."""
    size = f"{recipe.width}:{source.picture_height(recipe.width)}"
    colors = "in_color_matrix=bt709:in_range=tv:flags=bicubic+accurate_rnd+full_chroma_int+full_chroma_inp"
    return f"[0:v]fps={recipe.fps}:round=up,scale={size}:{colors},format=rgb24"


def encode(source: Source, kind: Format, recipe: Recipe, encoder: str, out: Path, stop: int | None = None) -> int:
    """Save one endless animation and return its size, or ``stop`` when it is as large as that and may be cut off.

    Colors that must be counted come from the whole part.
    """
    command = ["ffmpeg", "-v", "error", "-y", "-abort_on", "empty_output"]
    command += ["-ss", f"{source.offset:.6f}", "-t", f"{source.part.duration:.6f}", *video_input(source.file)]
    pictures = _picture_filter(source, recipe)
    if recipe.detail.colors is not None:
        palette = out.with_name("palette.png")
        colors = f"palettegen=max_colors={recipe.detail.colors}:stats_mode=full"
        _run([*command, "-filter_complex", f"{pictures},{colors}", "-frames:v", "1", "-update", "1", str(palette)])
        command += ["-i", str(palette)]
        pictures += "[picture];[picture][1:v]paletteuse=dither=sierra2_4a:diff_mode=rectangle"
    command += ["-filter_complex", f"{pictures},format={kind.pixels},{SRGB}", "-c:v", encoder]
    largest = [] if stop is None else ["-fs", str(stop)]
    _run([*command, *recipe.detail.arguments, *kind.arguments, *largest, str(out)])
    size = out.stat().st_size
    return size if stop is None else min(size, stop)


def _too_large(request: Request, source: Source, result: Result) -> ValueError:
    recipe, kind = result.recipe, request.format
    advice = ["choose a shorter part with --from and --to", "raise --max-mb"]
    if request.width is not None or request.fps is not None:
        advice.append("leave out --width and --fps")
    if kind.name != "webp":
        advice.append("use --format webp")
    size = f"{result.size / 1e6:.2f}" if result.size < request.stop else f"more than {request.stop / 1e6:g}"
    return ValueError(
        f"cannot save {source.part.duration:g} s as {kind.name} within {request.limit / 1e6:g} MB: the smallest try "
        f"has {size} MB at {recipe.width} px, {rate_name(recipe.fps)} fps and {recipe.detail.name}: "
        f"{', '.join(advice[:-1])} or {advice[-1]}"
    )


def save(request: Request, source: Source, recipes: Sequence[Recipe], encoder: str, out: Path) -> Result:
    """Save the best animation within the limit. One that is too large never reaches ``out``."""
    with tempfile.TemporaryDirectory(prefix="reels-preview-") as folder:
        files: dict[Recipe, Path] = {}

        def weigh(recipe: Recipe) -> int:
            files[recipe] = Path(folder) / f"try{len(files)}"
            return encode(source, request.format, recipe, encoder, files[recipe], request.stop)

        result = search(recipes, weigh, request.limit)
        if result.size > request.limit:
            raise _too_large(request, source, result)
        shutil.copyfile(files[result.recipe], out)
    return result
