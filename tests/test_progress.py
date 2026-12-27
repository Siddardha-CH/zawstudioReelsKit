import contextlib
import io
import itertools
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit import progress
from reelskit.cli import console
from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.delivery.timing import Span
from reelskit.film import ffmpeg, hyperframes
from reelskit.film.hyperframes import CAPTURED_FRAME
from reelskit.film.spec import FilmSpec
from reelskit.motion import render as motion
from reelskit.motion.spec import MotionSpec
from reelskit.progress import FILTERED_FRAME, LineReporter, LogReporter, Reporter, Stage
from support import film_spec, touch

CONTROL = re.compile(r"[^\n\x20-\x7e]")
TALKING_PROGRAM = """
import sys
for frame in range(int(sys.argv[1]), int(sys.argv[2])):
    print(f"frame:{frame}    pts:{frame}       pts_time:0.5", "lavfi.reels=1", sep="\\n")
sys.stderr.write("error " * 50_000)
"""
FILM = """
import sys
from reelskit import progress
with progress.shown():
    progress.start("frames", 10)
    sys.stdin.readline()
    for _ in range(10):
        progress.advance()
print("rendered: film.mp4")
"""


class Clock:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True

    def screen(self) -> list[str]:
        """Play the output back and return what a person sees, line by line."""
        lines, column = [""], 0
        for character in self.getvalue():
            if character == "\n":
                lines.append("")
            elif character != "\r":
                lines[-1] = lines[-1][:column] + character + lines[-1][column + 1 :]
            column = 0 if character in "\r\n" else column + 1
        return [line.rstrip() for line in lines]


class StuckTerminal(Terminal):
    """Takes no text until it is released, as an old Windows console does while text is selected in it."""

    def __init__(self) -> None:
        super().__init__()
        self.reached = threading.Event()
        self.released = threading.Event()

    def write(self, text: str) -> int:
        self.reached.set()
        self.released.wait(10)
        return super().write(text)


def film(reporter: Reporter, clock: Clock, durations: Iterable[float]) -> None:
    """Finish one frame after each of the durations."""
    for duration in durations:
        clock.now += duration
        reporter.reach()


class TimeLeftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.reporter = Reporter(self.clock)

    def start(self, frames: int, later: float | None = 0.0) -> Stage:
        stage = Stage("frames", frames, later)
        self.reporter.start(stage)
        return stage

    def seconds_left(self, stage: Stage) -> int:
        found = re.search(r"(\d+):(\d+) left$", stage.text())
        self.assertIsNotNone(found, stage.text())
        return int(found[1]) * 60 + int(found[2]) if found else 0

    def assert_right_after_a_quarter(self, durations: list[float], tolerance: float = 0.2) -> None:
        stage, quarter = self.start(len(durations)), len(durations) // 4
        film(self.reporter, self.clock, durations[:quarter])
        real = sum(durations[quarter:])
        self.assertAlmostEqual(self.seconds_left(stage), real, delta=real * tolerance, msg=stage.text())

    def test_line_shows_frames_percent_speed_and_time_left(self) -> None:
        stage = self.start(400)
        film(self.reporter, self.clock, [0.1] * 100)
        self.assertEqual(stage.text(), "Render: frames 100/400, 25%, 10.0 frames/s, 0:30 left")

    def test_slow_start_does_not_count(self) -> None:
        for start in ([20.0], [1.0] * 5, [20.0, *([0.4] * 10)]):
            with self.subTest(start=start):
                self.assert_right_after_a_quarter([*start, *([0.1] * 400)])

    def test_uneven_frames_and_frames_in_groups_are_fine(self) -> None:
        self.assert_right_after_a_quarter([0.05, 0.15, 0.02, 0.18] * 150)
        self.assert_right_after_a_quarter([2.4, *([0.0] * 23)] * 24)

    def test_estimate_follows_a_new_speed(self) -> None:
        stage = self.start(1400)
        film(self.reporter, self.clock, [0.05] * 400)
        self.assertEqual(self.seconds_left(stage), 50)
        film(self.reporter, self.clock, [0.2] * 300)
        self.assertAlmostEqual(self.seconds_left(stage), 700 * 0.2, delta=1)

    def test_no_time_and_speed_before_there_is_a_base(self) -> None:
        stage = self.start(100)
        self.assertEqual(stage.text(), "Render: frames 0/100, 0%")
        film(self.reporter, self.clock, [30.0, *([0.5] * 6)])
        self.assertEqual(stage.text(), "Render: frames 7/100, 7%")
        film(self.reporter, self.clock, [0.5])
        self.assertEqual(stage.text(), "Render: frames 8/100, 8%, 2.0 frames/s, 0:46 left")

    def test_time_of_the_next_stages_is_included(self) -> None:
        for later, expected in ((0.0, ""), (0.5, ", 0:05 left"), (None, "")):
            with self.subTest(later=later):
                stage = self.start(100, later)
                film(self.reporter, self.clock, [0.1] * 100)
                self.assertEqual(stage.text(), f"Render: frames 100/100, 100%, 10.0 frames/s{expected}")
        stage = self.start(200, None)
        film(self.reporter, self.clock, [0.1] * 100)
        self.assertNotIn("left", stage.text())

    def test_harder_frames_later_in_the_film_are_expected(self) -> None:
        work = [min(frames, 100) + 2.0 * max(0, frames - 100) for frames in range(401)]
        stage = Stage("frames", 400, work=work.__getitem__)
        self.reporter.start(stage)
        film(self.reporter, self.clock, [0.1] * 100)
        self.assertEqual(stage.text(), "Render: frames 100/400, 25%, 10.0 frames/s, 1:00 left")
        film(self.reporter, self.clock, [0.2] * 200)
        self.assertEqual(self.seconds_left(stage), 20)

    def test_long_render_shows_hours(self) -> None:
        stage = self.start(8000)
        film(self.reporter, self.clock, [0.5] * 100)
        self.assertTrue(stage.text().endswith(", 1:05:50 left"), stage.text())

    def test_frames_from_a_program_never_run_backwards_or_past_the_end(self) -> None:
        stage = self.start(10)
        for reported, expected in ((4, 4), (2, 4), (-3, 4), (99, 10)):
            self.reporter.reach(reported)
            self.assertEqual(stage.done, expected)


class LogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock, self.stream = Clock(), io.StringIO()
        self.reporter = LogReporter(self.stream, self.clock)

    def test_log_gets_one_plain_line_for_every_10_percent(self) -> None:
        self.reporter.start(Stage("sound"))
        for name in ("frames", "joining"):
            stage = Stage(name, 360)
            self.reporter.start(stage)
            film(self.reporter, self.clock, [0.12] * 360)
        self.reporter.start(Stage("checks"))
        text = self.stream.getvalue()
        self.assertNotRegex(text, CONTROL)
        lines = text.splitlines()
        self.assertEqual((lines[0], lines[-1], len(lines)), ("Render: sound", "Render: checks", 24))
        for name, group in (("frames", lines[1:12]), ("joining", lines[12:23])):
            self.assertEqual([line.split(",")[1] for line in group], [f" {step * 10}%" for step in range(11)])
            self.assertTrue(all(line.startswith(f"Render: {name} ") for line in group), group)

    def test_short_film_skips_steps_instead_of_repeating_them(self) -> None:
        stage = Stage("frames", 4)
        self.reporter.start(stage)
        film(self.reporter, self.clock, [1.0] * 4)
        lines = self.stream.getvalue().splitlines()
        self.assertEqual([line.split(", ")[1] for line in lines], ["0%", "25%", "50%", "75%", "100%"])

    def test_closed_log_does_not_stop_the_render(self) -> None:
        full = mock.Mock(**{"write.side_effect": OSError("disk full"), "fileno.side_effect": io.UnsupportedOperation})
        self.stream.close()
        for stream in (full, self.stream):
            LogReporter(stream).start(Stage("frames", 5))
            line = LineReporter(stream)
            line.start(Stage("frames", 5))
            line.draw()

    def test_reader_that_leaves_early_does_not_change_the_exit_code(self) -> None:
        pipe, command = subprocess.PIPE, [sys.executable, "-c", FILM]
        with subprocess.Popen(command, stdin=pipe, stdout=pipe, stderr=pipe, text=True) as process:
            assert process.stdin and process.stdout and process.stderr
            self.assertEqual(process.stdout.readline(), "Render: frames 0/10, 0%\n")
            process.stdout.close()
            process.stdin.write("\n")
            process.stdin.close()
            errors = process.stderr.read()
        self.assertEqual((process.returncode, errors), (0, ""))


class TerminalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.columns("100")
        self.terminal = Terminal()
        self.enterContext(contextlib.redirect_stdout(self.terminal))
        self.enterContext(contextlib.redirect_stderr(self.terminal))

    def columns(self, value: str) -> None:
        self.enterContext(mock.patch.dict(os.environ, {"COLUMNS": value, "TERM": "xterm", "CI": ""}))

    @contextlib.contextmanager
    def stage(self) -> Iterator[None]:
        with progress.shown():
            progress.start("frames", 100)
            yield

    def test_messages_stand_above_the_line_and_stay_whole(self) -> None:
        print("Settings: 30 fps")
        with self.stage():
            console.success("rendered: film.mp4")
            progress.advance()
            console.warning("quiet")
            console.failure("too loud")
            print("one", "two", 3, sep="\n")
            sys.stdout.writelines(["four\n", "five\n"])
            seen = ["Settings: 30 fps", "[OK] rendered: film.mp4", "[WARN] quiet", "[FAIL] too loud"]
            seen += ["one", "two", "3", "four", "five"]
            self.assertEqual(self.terminal.screen(), [*seen, "Render: frames 1/100, 1%"])
        print("end")
        self.assertEqual(self.terminal.screen(), [*seen, "end", ""])

    def test_unfinished_message_is_not_overwritten(self) -> None:
        with self.stage():
            print("Measuring ", end="")
            progress.start("joining")
            self.assertEqual(self.terminal.screen(), ["Measuring"])
            print("done")
            self.assertEqual(self.terminal.screen(), ["Measuring done", "Render: joining"])

    def test_error_and_ctrl_c_leave_a_clean_line(self) -> None:
        for number, error in enumerate((RuntimeError, KeyboardInterrupt, SystemExit), start=1):
            with self.subTest(error=error):
                with contextlib.suppress(error), self.stage():
                    raise error
                progress.start("frames", 100)
                console.failure(f"stopped {number}")
                self.assertEqual(self.terminal.screen()[number - 1 :], [f"[FAIL] stopped {number}", ""])

    def test_stream_that_was_kept_shows_no_line_after_the_render(self) -> None:
        with self.stage():
            kept = sys.stderr
            print("Measuring ", end="")
        print("stopped")
        kept.write("late message\n")
        progress.advance()
        self.assertEqual(self.terminal.screen(), ["Measuring stopped", "late message", ""])

    def test_messages_of_other_threads_never_mix_with_the_line(self) -> None:
        def speak(name: int) -> None:
            for number in range(50):
                console.warning(f"{name}-{number}")
                progress.start("frames", 100 + number)

        with self.stage():
            threads = [threading.Thread(target=speak, args=(name,)) for name in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        spoken = "".join(line.removeprefix("[WARN] ") + " " for line in self.terminal.screen())
        expected = {f"{name}-{number}" for name in range(4) for number in range(50)}
        self.assertEqual(set(re.findall(r"\d-\d+", spoken)), expected)
        self.assertNotIn("Render", spoken)

    def test_line_changes_at_most_ten_times_per_second(self) -> None:
        clock = Clock()
        reporter = LineReporter(self.terminal, clock)
        with mock.patch.object(reporter, "_show") as shown:
            reporter.start(Stage("frames", 5000))
            film(reporter, clock, itertools.repeat(0.002, 5000))
        self.assertLessEqual(shown.call_count, 102)
        self.assertGreater(shown.call_count, 90)

    def test_terminal_that_takes_no_text_does_not_hold_the_render(self) -> None:
        terminal = StuckTerminal()
        with contextlib.redirect_stdout(terminal), self.stage():
            self.assertTrue(terminal.reached.wait(10))
            for _ in range(99):
                progress.advance()
            with progress.read_frames() as output:
                os.write(output, b"frame:99    pts:99\n" * 5000)
            self.assertEqual(terminal.getvalue(), "")
            terminal.released.set()
            print("rendered")
            self.assertEqual(terminal.screen(), ["rendered", "Render: frames 100/100, 100%"])
        self.assertEqual(terminal.screen(), ["rendered", ""])

    def test_narrow_terminal_keeps_what_matters_on_one_line(self) -> None:
        clock = Clock()
        for columns, expected in (
            ("80", "Render: frames 100/400, 25%, 10.0 frames/s, 0:30 left"),
            ("54", "Render: frames 100/400, 25%, 10.0 frames/s, 0:30 left"),
            ("53", "Render: frames 100/400, 25%, 0:30 left"),
            ("38", "Render: frames 25%, 0:30 left"),
            ("20", "Render: frames 25%,"),
        ):
            with self.subTest(columns=columns):
                self.columns(columns)
                terminal, stage = Terminal(), Stage("frames", 400)
                reporter = LineReporter(terminal, clock)
                reporter.start(stage)
                film(reporter, clock, [0.1] * 100)
                reporter.draw()
                self.assertEqual(terminal.screen(), [expected])
                self.assertLess(max(map(len, terminal.getvalue().split("\r"))), int(columns))

    def test_shorter_line_wipes_the_longer_one(self) -> None:
        with self.stage():
            for name in ("frames of a long film", "checks"):
                progress.start(name)
                self.wait_for([f"Render: {name}"])

    def wait_for(self, expected: list[str]) -> None:
        """Wait for the thread that draws the line."""
        end = time.monotonic() + 10
        while self.terminal.screen() != expected and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(self.terminal.screen(), expected)

    def test_ci_and_a_simple_terminal_get_a_log(self) -> None:
        for changes in ({"CI": "true"}, {"TERM": "dumb"}):
            with self.subTest(changes=changes), mock.patch.dict(os.environ, changes):
                terminal = Terminal()
                with contextlib.redirect_stdout(terminal):
                    with self.stage():
                        console.success("rendered")
                    progress.start("nothing")
                self.assertEqual(terminal.getvalue(), "Render: frames 0/100, 0%\n[OK] rendered\n")

    def test_no_colors_and_no_other_control_characters(self) -> None:
        with self.stage():
            console.success("rendered")
        self.assertNotRegex(self.terminal.getvalue().replace("\r", ""), CONTROL)

    def test_only_a_render_shows_something(self) -> None:
        progress.start("frames", 100)
        progress.advance()
        self.assertEqual(self.terminal.getvalue(), "")
        with contextlib.redirect_stdout(None), self.stage():
            progress.advance()
        self.assertEqual(self.terminal.getvalue(), "")


class ProgramTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stage = Stage("frames", 5000)
        reporter = Reporter()
        reporter.start(self.stage)
        self.enterContext(mock.patch.object(progress, "_reporter", reporter))

    def test_frames_are_counted_while_a_long_error_text_is_kept(self) -> None:
        for first, last in ((0, 3000), (60, 4060)):
            with self.subTest(first=first):
                command = [sys.executable, "-c", TALKING_PROGRAM, str(first), str(last)]
                with progress.read_frames(first=first) as output:
                    result = subprocess.run(command, stdout=output, stderr=subprocess.PIPE, check=False)
                self.assertEqual(self.stage.done, last - first)
                self.assertEqual(len(result.stderr), 300_000)

    def test_error_ends_the_reader(self) -> None:
        threads = threading.active_count()
        with contextlib.suppress(KeyboardInterrupt), progress.read_frames() as output:
            os.write(output, b"frame:7    pts:7\n")
            raise KeyboardInterrupt
        self.assertEqual((self.stage.done, threading.active_count()), (8, threads))
        with self.assertRaises(OSError):
            os.fstat(output)

    def test_only_lines_about_frames_count(self) -> None:
        captured = b'@hf-progress {"code":"capture","done":86,"total":90,"pct":68}\n'
        for pattern, line, number in (
            (FILTERED_FRAME, b"frame:12   pts:6144    pts_time:0.4\n", b"12"),
            (FILTERED_FRAME, b"reels=1\n", None),
            (CAPTURED_FRAME, captured, b"86"),
            (CAPTURED_FRAME, captured.replace(b"capture", b"encode"), None),
            (CAPTURED_FRAME, b'@hf-progress {"code":"start_browsers","pct":25}\n', None),
        ):
            with self.subTest(line=line):
                found = pattern.match(line)
                self.assertEqual(found and found[1], number)


class EngineTests(unittest.TestCase):
    """The programs and the browsers are replaced, so only the reports of the engines are checked."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "film.mp4", SIZES["720p"], QUALITIES["draft"]
        self.stages = self.enterContext(mock.patch.object(progress, "start"))

    def finish(self, command: list[str], *_: Any) -> None:
        self.command = " ".join(command)
        touch(Path(command[-1]))

    def assert_stages(self, *expected: Any) -> None:
        self.assertEqual(self.stages.call_args_list, list(expected))
        self.stages.reset_mock()
        self.assertIn(f",{progress.FRAME_FILTER}", self.command)

    def test_text_film(self) -> None:
        def run(_spec: Any, _root: Any, command: list[str], _target: Any, _parts: Any, first_frame: int) -> None:
            self.first = first_frame
            self.finish(command)

        for span, frames, first in ((None, 450, 0), (Span(120, 240, 30), 120, 120)):
            with self.subTest(span=span), mock.patch.object(ffmpeg, "_run", side_effect=run):
                ffmpeg.render(film_spec(), self.root, *self.output, span)
                self.assertEqual(self.stages.call_args.kwargs["work"](frames), frames)
                self.assert_stages(mock.call("frames", frames, work=mock.ANY))
                self.assertEqual(self.first, first)

    def test_animated_film_counts_the_joining_in_the_time_left(self) -> None:
        spec = MotionSpec(page="film/index.html", duration=2, fps=30, samples=16)
        steps = {"read_cues": lambda *_: (), "_capture": lambda *_: [], "_run": self.finish}
        replaced = {"_require_tools": mock.DEFAULT, **steps}
        with mock.patch.multiple(motion, **replaced):
            motion.render(spec, self.root, self.output[0], size=SIZES["720p"], quality=QUALITIES["draft"])
        share = motion.JOINING_SHARE / 16
        self.assert_stages(mock.call("sound"), mock.call("frames", 60, later=share), mock.call("joining", 60))

    def test_hyperframes_film(self) -> None:
        spec = FilmSpec.from_dict({"duration_s": 4, "fps": 30, "composition": "film/index.html"})
        replaced = {"_capture": mock.DEFAULT, "_require_length": mock.DEFAULT, "_sound": lambda *_: []}
        with mock.patch.multiple(hyperframes, _run=self.finish, **replaced):
            hyperframes.render(spec, self.root, *self.output)
        self.assert_stages(mock.call("frames", 120, later=None), mock.call("joining", 120))


if __name__ == "__main__":
    unittest.main()
