"""Search a film for dangerous flashing by the definitions of WCAG 2.2, success criterion 2.3.1.

Requires numpy from the ``motion`` extra. This is help for the author of a film, not a medical test.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections import deque
from collections.abc import Generator, Iterable
from contextlib import closing
from dataclasses import dataclass
from itertools import cycle, islice, pairwise
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from reelskit.delivery.encoding import COLOR_TAGS, video_arguments
from reelskit.delivery.footage import Clip, UnusableClipError, probe
from reelskit.delivery.output import replacing
from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.delivery.stills import FORMATS
from reelskit.delivery.timing import Span
from reelskit.delivery.video_input import video_input
from reelskit.standards import (
    FLASH_DARK_LUMINANCE,
    FLASH_FIELD_SHARE,
    FLASH_FIELD_SIZE,
    FLASH_LUMINANCE_STEP,
    FLASH_VIEW_SIZE,
    MAX_FLASHES_PER_S,
    RED_FLASH_COLOR_STEP,
    RED_FLASH_MIN_LIGHT,
    RED_FLASH_SHARE,
)

type Frame = NDArray[np.uint8]
type Numbers = NDArray[np.float32]
type Mask = NDArray[np.bool_]

COLUMNS, ROWS = 90, 160
MIN_RATE = 60
FRAMES_PER_PART = 4
SOFTEN_FRAMES = (2, 240)
HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})
FIELD_COLUMNS = round(COLUMNS * FLASH_FIELD_SIZE[0] / FLASH_VIEW_SIZE[0])
FIELD_ROWS = round(ROWS * FLASH_FIELD_SIZE[1] / FLASH_VIEW_SIZE[1])
MAX_AREA = FLASH_FIELD_SHARE * FIELD_COLUMNS * FIELD_ROWS
MAX_TURNS = 2 * MAX_FLASHES_PER_S
LUMINANCE = np.array([0.2126, 0.7152, 0.0722], np.float32)
XYZ = np.array(
    [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]],
    np.float32,
)


@dataclass(frozen=True, slots=True)
class Flashing:
    """Part of a film with too many flashes. ``flashes`` is the highest number within one second.

    A flash is a change and the change back, so one change is half a flash. ``frames`` show both states in turns.
    ``loops`` tells that the part goes on when the film starts again.
    """

    span: Span
    flashes: float
    red: bool
    frames: tuple[int, ...]
    loops: bool = False


@dataclass(frozen=True, slots=True)
class Check:
    """Result for one film. The film passes when it has no part with too many flashes."""

    film: Path
    clip: Clip
    parts: tuple[Flashing, ...]


def _linear_values() -> Numbers:
    """Return the linear light of each 8-bit sRGB value."""
    value = np.arange(256) / 255
    return np.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4).astype(np.float32)


LINEAR = _linear_values()


def _chromaticity(light: Numbers) -> Numbers:
    """Return the position of linear RGB colors in the CIE 1976 UCS diagram."""
    x, y, z = np.moveaxis(light @ XYZ.T, -1, 0)
    position: Numbers = np.stack([4 * x, 9 * y], axis=-1) / (x + 15 * y + 3 * z)[..., None]
    return position


PURE_RED = _chromaticity(np.array([1, 0, 0], np.float32))


def _distance(first: Numbers, second: Numbers) -> Numbers:
    distance: Numbers = np.hypot(first[..., 0] - second[..., 0], first[..., 1] - second[..., 1])
    return distance


class _Brightness:
    """Follows the relative luminance of every cell from one peak or valley to the next."""

    def __init__(self) -> None:
        self._low = np.full((ROWS, COLUMNS), np.inf, np.float32)
        self._high = -self._low
        self._direction = np.zeros((ROWS, COLUMNS), np.int8)

    def turns(self, light: Numbers) -> Mask:
        """Return the cells that have now changed enough since their last peak or valley."""
        value = light @ LUMINANCE
        self._low = np.minimum(self._low, value)
        self._high = np.maximum(self._high, value)
        rises = (self._direction <= 0) & (self._low < FLASH_DARK_LUMINANCE)
        rises &= value - self._low >= FLASH_LUMINANCE_STEP
        falls = (self._direction >= 0) & (value < FLASH_DARK_LUMINANCE)
        falls &= self._high - value >= FLASH_LUMINANCE_STEP
        turned: Mask = rises | falls
        self._direction[rises], self._direction[falls] = 1, -1
        self._low[turned] = self._high[turned] = value[turned]
        return turned


class _Redness:
    """Follows every cell between saturated red and other colors. It keeps the strongest state of both sides."""

    def __init__(self) -> None:
        self._red = np.full((ROWS, COLUMNS, 2), np.nan, np.float32)
        self._other = self._red.copy()
        self._direction = np.zeros((ROWS, COLUMNS), np.int8)

    def turns(self, light: Numbers) -> Mask:
        """Return the cells that have now changed enough to or from saturated red. Black counts as a neutral color."""
        light = np.where(light.sum(axis=-1, keepdims=True) < RED_FLASH_MIN_LIGHT, np.float32(1), light)
        red = light[..., 0] >= RED_FLASH_SHARE * light.sum(axis=-1)
        position = _chromaticity(light)
        self._keep_strongest(red, position)
        reddens = red & (self._direction <= 0) & (_distance(position, self._other) > RED_FLASH_COLOR_STEP)
        fades = ~red & (self._direction >= 0) & (_distance(position, self._red) > RED_FLASH_COLOR_STEP)
        self._direction[reddens], self._direction[fades] = 1, -1
        self._red[reddens], self._other[fades] = position[reddens], position[fades]
        turned: Mask = reddens | fades
        return turned

    def _keep_strongest(self, red: Mask, position: Numbers) -> None:
        """Replace a red state by one nearer to pure red, and another state by one further from it. NaN is none yet."""
        distance = _distance(position, PURE_RED)
        redder = red & ~(distance >= _distance(self._red, PURE_RED))
        paler = ~red & ~(distance <= _distance(self._other, PURE_RED))
        self._red[redder], self._other[paler] = position[redder], position[paler]


def _too_large(area: Mask) -> bool:
    """Tell whether the marked cells fill too much of any 10 degree field of the picture."""
    if np.count_nonzero(area) <= MAX_AREA:
        return False
    total = np.pad(area.cumsum(axis=0).cumsum(axis=1), ((1, 0), (1, 0)))
    rows = total[FIELD_ROWS:] - total[:-FIELD_ROWS]
    return bool((rows[:, FIELD_COLUMNS:] - rows[:, :-FIELD_COLUMNS]).max() > MAX_AREA)


@dataclass(slots=True)
class _Part:
    first: int
    end: int
    frames: list[int]
    flashes: float = 0


class _Search:
    """Counts the turns of every cell within the last second and collects the parts with too many of them."""

    def __init__(self, signal: _Brightness | _Redness, rate: int) -> None:
        self._signal = signal
        self._second = deque([np.zeros((ROWS, COLUMNS), np.bool_)] * rate, maxlen=rate)
        self._count = np.zeros((ROWS, COLUMNS), np.int16)
        self._open = False
        self._length = 0
        self.parts: list[_Part] = []

    def add(self, light: Numbers) -> None:
        turned = self._signal.turns(light)
        self._count += turned
        self._count -= self._second[0]
        self._second.append(turned)
        self._length += 1
        area = self._count > MAX_TURNS
        if not _too_large(area):
            self._open = False
            return
        if not self._open:
            self._begin(area)
        part = self.parts[-1]
        part.flashes = max(part.flashes, self._flashes())
        if turned[area].any():
            part.end = self._length

    def _begin(self, area: Mask) -> None:
        """Start a part at the first turn of most of its area, or go on with the last part when the two touch."""
        share = np.array([turned[area].mean() for turned in self._second])
        start = self._length - len(self._second)
        turns = [start + int(index) for index in np.flatnonzero(share >= share.max() / 2)]
        if not self.parts or turns[0] >= self.parts[-1].end:
            middles = [(turn + following) // 2 for turn, following in pairwise([*turns, self._length])]
            self.parts.append(_Part(turns[0], self._length, middles[:FRAMES_PER_PART]))
        self._open = True

    def _flashes(self) -> float:
        """Return how many flashes a large enough area shows. It is called only when there are too many."""
        turns = MAX_TURNS + 1
        while _too_large(self._count > turns):
            turns += 1
        return turns / 2


def find(frames: Iterable[Frame], rate: int) -> list[Flashing]:
    """Return the parts with too many flashes. The first second comes again at the end, as in a reel that loops."""
    searches = (_Search(_Brightness(), rate), _Search(_Redness(), rate))
    beginning: list[Frame] = []
    length = 0
    for length, frame in enumerate(frames, 1):
        if length <= rate:
            beginning.append(frame)
        _add(searches, frame)
    for frame in islice(cycle(beginning), rate):
        _add(searches, frame)
    found = [
        _flashing(part, length, rate, red=red)
        for red, search in zip((False, True), searches, strict=True)
        for part in search.parts
        if part.first < length
    ]
    return sorted(found, key=lambda part: part.span.first)


def _add(searches: Iterable[_Search], frame: Frame) -> None:
    light = LINEAR[frame]
    for search in searches:
        search.add(light)


def _flashing(part: _Part, length: int, rate: int, *, red: bool) -> Flashing:
    """Describe a part by frames of the film, also when it goes on after the end."""
    span = Span(part.first, min(part.end, length), rate)
    return Flashing(span, part.flashes, red, tuple(frame % length for frame in part.frames), part.end > length)


def measure(film: Path) -> Check:
    """Search a finished film. The time grows with its length, the memory does not."""
    if not film.is_file():
        raise FileNotFoundError(f"there is no film {film}, check the path")
    if missing := [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH, so the film cannot be checked")
    try:
        clip = probe(film)
    except UnusableClipError as error:
        raise ValueError(f"cannot check {film}: {error}") from error
    _refuse_hdr(film)
    rate = max(MIN_RATE, round(clip.fps))
    with closing(_read(film, rate)) as frames:
        return Check(film, clip, tuple(find(frames, rate)))


def _stream_values(film: Path, streams: str, entry: str) -> list[str]:
    """Return what ffprobe says about each of the chosen streams, for example the names of their codecs."""
    command = ["ffprobe", "-v", "error", "-select_streams", streams, "-show_entries", f"stream={entry}"]
    result = subprocess.run([*command, "-of", "csv=p=0", *video_input(film)], capture_output=True, check=False)
    return result.stdout.decode("utf-8", "replace").replace(",", " ").split()


def _refuse_hdr(film: Path) -> None:
    if HDR_TRANSFERS & set(_stream_values(film, "v:0", "color_transfer")):
        raise ValueError(f"cannot check {film}: WCAG measures HDR in another way, so convert the film to SDR first")


def _read(film: Path, rate: int) -> Generator[Frame]:
    """Yield small pictures at a constant rate. A film that ffmpeg reads only in part is an error, not a pass."""
    filters = f"scale={COLUMNS}:{ROWS}:flags=area,fps={rate},format=rgb24"
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *video_input(film), "-map", "0:v:0", "-vf", filters]
    command += ["-f", "rawvideo", "-"]
    size = COLUMNS * ROWS * 3
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            while process.stdout is not None and len(data := process.stdout.read(size)) == size:
                yield np.frombuffer(data, np.uint8).reshape(ROWS, COLUMNS, 3)
        except BaseException:
            process.kill()
            raise
    if process.returncode != 0:
        raise ValueError(f"cannot read all of {film}, so it is not checked: it is damaged or not fully copied")


def _run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")


def frames_folder(film: Path) -> Path:
    """Return the folder for the pictures. The full name keeps ``a.mov`` and ``a.mp4`` apart."""
    return film.with_name(f"{film.name}-flashing")


def remove_frames(film: Path) -> None:
    """Delete the pictures of an earlier check, so that they never describe an older film."""
    folder = frames_folder(film)
    for picture in folder.glob("flash-*.jpg"):
        picture.unlink()
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def save_frames(check: Check) -> list[Path]:
    """Save pictures of every part in a folder next to the film, named after their time in seconds."""
    remove_frames(check.film)
    folder = frames_folder(check.film)
    rate = check.parts[0].span.fps
    numbers = sorted({frame for part in check.parts for frame in part.frames})
    chosen = "+".join(f"eq(n,{number})" for number in numbers)
    with tempfile.TemporaryDirectory(prefix="reels-flashing-") as temporary:
        command = ["ffmpeg", "-nostdin", "-v", "error", *video_input(check.film), "-map", "0:v:0"]
        command += ["-vf", f"fps={rate},select='{chosen}'", "-fps_mode", "passthrough", *FORMATS[".jpg"]]
        _run([*command, "-frames:v", str(len(numbers)), str(Path(temporary) / "%d.jpg")])
        folder.mkdir(exist_ok=True)
        saved = [folder / f"flash-{number / rate:07.3f}s.jpg" for number in numbers]
        for index, picture in enumerate(saved, 1):
            shutil.move(Path(temporary) / f"{index}.jpg", picture)
    return saved


def softened_file(film: Path) -> Path:
    return film.with_name(f"{film.name}.softened.mp4")


def soften(check: Check) -> Path:
    """Write a copy with weaker flashes next to the film. The film itself is never changed.

    AAC sound is copied. Any other sound becomes AAC, because MP4 cannot hold every codec.
    """
    clip, fps = check.clip, max(1, round(check.clip.fps))
    size = next((size for size in SIZES.values() if size.height >= max(clip.width, clip.height)), SIZES["4k"])
    window = min(max(fps, SOFTEN_FRAMES[0]), SOFTEN_FRAMES[1])
    filters = f"photosensitivity=frames={window},scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{COLOR_TAGS}"
    out = softened_file(check.film)
    with replacing(out) as target:
        command = ["ffmpeg", "-nostdin", "-v", "error", "-y", *video_input(check.film), "-map", "0:v:0", "-map", "0:a?"]
        command += ["-vf", filters, *video_arguments(fps, size, QUALITIES["standard"])]
        for number, codec in enumerate(_stream_values(check.film, "a", "codec_name")):
            command += [f"-c:a:{number}", "copy" if codec == "aac" else "aac"]
        _run([*command, "-b:a", "320k", "-ar", "48000", "-movflags", "+faststart", str(target)])
    return out
