from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, TextIO, cast

UPDATE_S = 0.1
START_SHARE = 0.25
BASE_S = 3.0
LOG_STEP = 10
READER_LIMIT_S = 1.0
FRAME_FILTER = "metadata=add:key=reels:value=1,metadata=print:file=-:direct=1"
FILTERED_FRAME = re.compile(rb"frame:(\d+)")

type Clock = Callable[[], float]


class Pace:
    """Speed since the first frame without the first quarter of that time, because a render starts slower."""

    def __init__(self) -> None:
        self._points: deque[tuple[float, int]] = deque()
        self._begin = 0.0

    def add(self, now: float, done: int) -> None:
        if not self._points:
            self._begin = now
        self._points.append((now, done))
        start = self._begin + (now - self._begin) * START_SHARE
        while len(self._points) > 2 and self._points[1][0] <= start:
            self._points.popleft()

    def measured(self) -> tuple[float, int, int] | None:
        """Return the rest of that time with its first and last frame, or None until it is long enough to be useful."""
        if not self._points:
            return None
        (begin, first), (end, last) = self._points[0], self._points[-1]
        return (end - begin, first, last) if end - begin >= BASE_S and last > first else None


def _clock_text(seconds: float) -> str:
    minutes, rest = divmod(max(1, round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


@dataclass
class Stage:
    """One stage of a render. ``later`` is the usual time of the stages after it, as a share of the time of this one.

    It is None when that time is unknown. The line then has no time left, because a wrong one is worse than none.
    ``work`` tells how much work is done after a number of frames, for a film whose frames are not equally hard to draw.
    """

    name: str
    frames: int = 0
    later: float | None = 0.0
    work: Callable[[int], float] = float
    done: int = 0
    pace: Pace = field(default_factory=Pace)

    @property
    def percent(self) -> int:
        return self.done * 100 // self.frames if self.frames else 0

    def text(self, width: int = sys.maxsize) -> str:
        """Describe the stage in one line. A narrow terminal loses the speed first and then the frames."""
        if not self.frames:
            return f"Render: {self.name}"[:width]
        frames, percent = f"{self.done}/{self.frames}", f"{self.percent}%"
        speed, left = self._speed_and_time_left()
        choices = ([frames, percent, *speed, *left], [frames, percent, *left], [percent, *left])
        lines = [f"Render: {self.name} {', '.join(parts)}" for parts in choices]
        return next((line for line in lines if len(line) <= width), lines[-1][:width])

    def _speed_and_time_left(self) -> tuple[list[str], list[str]]:
        measured = self.pace.measured()
        if measured is None:
            return [], []
        seconds, first, last = measured
        speed = [f"{(last - first) / seconds:.1f} frames/s"]
        work_left = 0 if self.later is None else self.work(self.frames) * (1 + self.later) - self.work(self.done)
        time_left = work_left * seconds / (self.work(last) - self.work(first))
        return speed, [f"{_clock_text(time_left)} left"] if work_left > 0 else []


class Reporter:
    """Keeps the current stage and shows nothing, so that the engines can report without knowing who listens."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._stage: Stage | None = None
        self._updated = 0.0

    def start(self, stage: Stage) -> None:
        with self._lock:
            self._stage = stage
            self._show(stage)

    def reach(self, done: int | None = None) -> None:
        """Take over the number of finished frames, or count one more."""
        with self._lock:
            stage = self._stage
            if stage is None or not stage.frames:
                return
            stage.done = min(stage.frames, max(stage.done, stage.done + 1 if done is None else done))
            now = self._clock()
            if stage.done and (stage.done == stage.frames or now - self._updated >= UPDATE_S):
                self._updated = now
                stage.pace.add(now, stage.done)
                self._show(stage)

    def _show(self, stage: Stage) -> None:
        pass


def _put(stream: TextIO, text: str) -> None:
    """Write at once. A closed window or a full disk must not stop the render because of its progress."""
    try:
        stream.write(text)
        stream.flush()
    except (OSError, ValueError) as error:
        with contextlib.suppress(OSError, ValueError):
            leave_closed_pipe(stream, error)


def leave_closed_pipe(stream: TextIO, error: Exception) -> bool:
    """Send the rest of the output to nowhere when its reader has left, as ``head`` does after the lines it wants.

    The failed text stays in the stream. Python would write it again at the end, fail and change the exit code.
    Windows reports a closed pipe in two ways. The result is False when the error has another reason.
    """
    target = stream.fileno()
    if not isinstance(error, BrokenPipeError) and not stat.S_ISFIFO(os.fstat(target).st_mode):
        return False
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, target)
    os.close(nowhere)
    return True


class LogReporter(Reporter):
    """Prints a line when a stage starts and one for every 10 percent of its frames."""

    def __init__(self, stream: TextIO, clock: Clock = time.monotonic) -> None:
        super().__init__(clock)
        self._stream = stream
        self._printed: tuple[str, int] | None = None

    def _show(self, stage: Stage) -> None:
        step = stage.percent // LOG_STEP
        if self._printed is None or self._printed[0] != stage.name or self._printed[1] < step:
            self._printed = (stage.name, step)
            _put(self._stream, stage.text() + "\n")


class LineReporter(Reporter):
    """Changes one line of a terminal. The cursor waits at its start, so other text never continues the line.

    A thread draws the line, because a terminal can stop taking text, for example an old Windows console while text is
    selected in it. The render goes on in that time.
    """

    def __init__(self, stream: TextIO, clock: Clock = time.monotonic) -> None:
        super().__init__(clock)
        self._stream = stream
        self._length = 0
        self._paused = False
        self._terminal = threading.RLock()
        self._changed = threading.Event()
        self._finished = False

    def _show(self, stage: Stage) -> None:
        self._changed.set()

    @contextlib.contextmanager
    def drawing(self) -> Iterator[None]:
        """Draw the line in this block and remove it at the end."""
        drawer = threading.Thread(target=self._draw_changes, daemon=True)
        drawer.start()
        try:
            yield
        finally:
            self._finish()
            drawer.join()

    def _draw_changes(self) -> None:
        while True:
            self._changed.wait()
            self._changed.clear()
            if self._finished:
                return
            self.draw()

    def draw(self) -> None:
        """Show the current stage, unless other text has not ended its line yet."""
        with self._terminal:
            with self._lock:
                text = self._stage.text(shutil.get_terminal_size().columns - 1) if self._stage else ""
            if text and not self._paused:
                self._paint(text)

    def _paint(self, text: str) -> None:
        if text or self._length:
            _put(self._stream, text.ljust(self._length) + "\r")
        self._length = len(text)

    def write_above(self, stream: TextIO, text: str) -> int:
        """Write other text in the place of the line, and show the line again below when that text has ended."""
        with self._terminal:
            self._paint("")
            written = stream.write(text)
            self._paused = not text.endswith("\n")
            self.draw()
            return written

    def _finish(self) -> None:
        """Remove the line for good, also when something kept the stream and still writes to it afterwards."""
        with self._terminal:
            self._paint("")
            with self._lock:
                self._stage = None
        self._finished = True
        self._changed.set()


class _Neighbour:
    """Stand-in for a standard stream, so that a message of any part never mixes with the progress line."""

    def __init__(self, stream: TextIO, reporter: LineReporter) -> None:
        self._stream = stream
        self._reporter = reporter

    def write(self, text: str) -> int:
        return self._reporter.write_above(self._stream, text) if text else 0

    def writelines(self, lines: list[str]) -> None:
        self.write("".join(lines))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


_reporter = Reporter()


def start(name: str, frames: int = 0, later: float | None = 0.0, work: Callable[[int], float] = float) -> None:
    """Begin a stage of the current render. ``Stage`` explains the values."""
    _reporter.start(Stage(name, frames, later, work))


def advance() -> None:
    """Count one more finished frame. Every thread may call it."""
    _reporter.reach()


@contextlib.contextmanager
def read_frames(pattern: re.Pattern[bytes] = FILTERED_FRAME, first: int = 0) -> Iterator[int]:
    """Give a file descriptor for the output of a program and report the frame numbers that the program writes to it.

    ``first`` is the number of the first frame that counts. A thread reads the output, so the program never waits.
    ffmpeg writes a number when ``FRAME_FILTER`` is its last filter. Its own ``-progress`` is of no use for the time
    left: it counts encoded frames, and the encoder holds back dozens of frames until the end.
    """
    source, target = os.pipe()
    reader = threading.Thread(target=_follow, args=(source, pattern, first), daemon=True)
    reader.start()
    try:
        yield target
    finally:
        os.close(target)
        reader.join(READER_LIMIT_S)


def _follow(source: int, pattern: re.Pattern[bytes], first: int) -> None:
    with open(source, "rb") as lines:
        for line in lines:
            if found := pattern.match(line):
                _reporter.reach(int(found[1]) - first + 1)


def _is_terminal(stream: TextIO) -> bool:
    return stream.isatty() and os.environ.get("TERM") != "dumb" and not os.environ.get("CI")


@contextlib.contextmanager
def _above(line: LineReporter) -> Iterator[None]:
    """Send everything that is printed in this block through the line, also the output of a user's ``compose()``."""
    output, errors = (stream and cast(TextIO, _Neighbour(stream, line)) for stream in (sys.stdout, sys.stderr))
    with line.drawing(), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        yield


@contextlib.contextmanager
def shown() -> Iterator[None]:
    """Show the progress of the render in this block: one changing line in a terminal, a few plain lines in a log."""
    global _reporter
    stream: TextIO | None = sys.stdout
    if stream is None:
        yield
        return
    line = LineReporter(stream) if _is_terminal(stream) else None
    previous, _reporter = _reporter, line or LogReporter(stream)
    try:
        with _above(line) if line else contextlib.nullcontext():
            yield
    finally:
        _reporter = previous
