from __future__ import annotations

import _thread
import asyncio
import contextlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.motion import render
from reelskit.motion.camera import MotionError
from reelskit.motion.spec import MotionSpec
from reelskit.work_folder import work_folder

PYTHON = getattr(sys, "_base_executable", sys.executable)
FAKE_FFMPEG = "import sys; target = open(sys.argv[-1], 'wb'); sys.stdin.buffer.read()"
SLOW_FFMPEG = "import sys, time; target = open(sys.argv[-1], 'wb'); time.sleep(8)"
FAILED_FFMPEG = "import sys; open(sys.argv[-1], 'wb').close(); sys.exit('encoder is missing')"
STOP_LIMIT_S = 5
UNSTOPPED_S = 8


class FakeCamera:
    """Camera without a browser. Every frame takes a moment, so a stop always finds unfinished work."""

    def __init__(self, loop: asyncio.AbstractEventLoop, *_: object, cut_clips: object = None) -> None:
        self.loop = loop
        self.wait_s = UNSTOPPED_S

    def expose(self, times: Sequence[float]) -> list[bytes]:
        time.sleep(0.02)
        return [b"frame" * 4096]

    def cues(self) -> tuple[()]:
        return ()

    def close(self) -> None:
        return

    def wait_for_browser(self) -> None:
        """Wait once in the event loop of the worker, as the Playwright sync API does."""
        asyncio._set_running_loop(None)
        self.loop.call_later(self.wait_s, self.loop.stop)
        self.wait_s = 0
        self.loop.run_forever()


class RenderStopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.root / "film.mp4"
        self.busy = threading.Event()
        self.closing_s = 0.0
        self.processes: list[subprocess.Popen[bytes]] = []
        self.popen = subprocess.Popen
        api = mock.Mock(sync_playwright=self.browser)
        self.enterContext(mock.patch.dict(sys.modules, {"playwright": mock.Mock(), "playwright.sync_api": api}))
        self.enterContext(mock.patch.object(tempfile, "tempdir", str(self.root)))
        self.enterContext(mock.patch.object(subprocess, "Popen", side_effect=self.start_process))
        self.enterContext(mock.patch.object(render, "_require_tools"))
        self.enterContext(mock.patch.object(render, "serve", return_value=contextlib.nullcontext("http://127.0.0.1")))
        self.use_ffmpeg(FAKE_FFMPEG)

    def use_ffmpeg(self, code: str) -> None:
        self.enterContext(mock.patch.object(render, "FFMPEG", [PYTHON, "-c", code]))

    def start_process(self, *arguments: Any, **options: Any) -> subprocess.Popen[bytes]:
        process = self.popen(*arguments, **options)
        self.processes.append(process)
        return process

    @contextlib.contextmanager
    def browser(self) -> Iterator[asyncio.AbstractEventLoop]:
        loop = asyncio.new_event_loop()
        asyncio._set_running_loop(loop)
        try:
            yield loop
        finally:
            asyncio._set_running_loop(None)
            time.sleep(self.closing_s)
            loop.close()

    def film(self, expose: Callable[[FakeCamera], None] = lambda camera: None) -> None:
        """Render a film with two workers. It takes eight seconds when nothing stops it."""
        busy = self.busy

        class Camera(FakeCamera):
            def expose(self, times: Sequence[float]) -> list[bytes]:
                busy.set()
                expose(self)
                return super().expose(times)

        spec = MotionSpec("film.html", UNSTOPPED_S * 100 / 30)
        with mock.patch.object(render, "Camera", Camera):
            render.render(spec, self.root, self.out, workers=2)

    def encode(self) -> None:
        render._run([*render.FFMPEG, str(self.out)])

    def outcome(self, call: Callable[[], None], *presses: float) -> BaseException | None:
        """Return the error of the call. Once it works, each pause ends with an interrupt of the main thread."""

        def press() -> None:
            while presses and not self.busy.is_set() and not self.out.exists():
                time.sleep(0.01)
            for pause in presses:
                time.sleep(pause)
                _thread.interrupt_main()

        error: BaseException | None = None
        presser = threading.Thread(target=press)
        threads = threading.active_count()
        presser.start()
        started = time.monotonic()
        try:
            call()
        except (KeyboardInterrupt, MotionError, OSError) as caught:
            error = caught
        seconds = time.monotonic() - started
        while presser.is_alive():
            with contextlib.suppress(KeyboardInterrupt):
                presser.join()
        self.assertLess(seconds, STOP_LIMIT_S)
        self.assertEqual(list(self.root.glob("reels-*")), [])
        self.assertEqual([process.args for process in self.processes if process.returncode is None], [])
        self.assertEqual(threading.active_count(), threads)
        return error

    def test_interrupt_ends_the_render_between_two_frames(self) -> None:
        self.assertIsInstance(self.outcome(self.film, 0.3), KeyboardInterrupt)

    def test_interrupt_ends_a_long_wait_for_the_browser(self) -> None:
        error = self.outcome(lambda: self.film(FakeCamera.wait_for_browser), 0.3)
        self.assertIsInstance(error, KeyboardInterrupt)

    def test_repeated_interrupt_does_not_break_the_cleanup(self) -> None:
        self.closing_s = 1
        self.assertIsInstance(self.outcome(self.film, 0.3, 0.3, 0.3), KeyboardInterrupt)

    def test_file_that_is_held_for_a_moment_is_removed_too(self) -> None:
        with work_folder() as folder:
            held = (folder / "000000.mp4").open("wb")
            release = threading.Timer(0.3, held.close)
            release.start()
        release.join()
        self.assertEqual(list(self.root.glob("reels-*")), [])

    def test_interrupt_explains_a_browser_that_failed_first(self) -> None:
        def fail(camera: FakeCamera) -> None:
            raise MotionError("the browser was closed")

        self.assertIsInstance(self.outcome(lambda: self.film(fail), 0.2), KeyboardInterrupt)

    def test_interrupt_explains_ffmpeg_that_failed_first(self) -> None:
        self.use_ffmpeg(FAILED_FFMPEG)
        self.assertIsInstance(self.outcome(self.encode, 0.2), KeyboardInterrupt)

    def test_interrupt_ends_the_last_encoding_step(self) -> None:
        self.use_ffmpeg(SLOW_FFMPEG)
        self.assertIsInstance(self.outcome(self.encode, 0.2), KeyboardInterrupt)

    def test_failed_worker_stops_the_others_and_is_reported(self) -> None:
        first = threading.Lock()

        def fail_once(camera: FakeCamera) -> None:
            if not first.acquire(blocking=False):
                camera.wait_for_browser()
            time.sleep(0.3)
            raise MotionError("the film page failed")

        self.assertEqual(str(self.outcome(lambda: self.film(fail_once))), "the film page failed")

    def test_failed_ffmpeg_keeps_its_own_message(self) -> None:
        self.use_ffmpeg(FAILED_FFMPEG)
        self.assertEqual(str(self.outcome(self.encode)), "ffmpeg failed: encoder is missing")

    def test_ffmpeg_that_fails_before_the_last_frame_keeps_its_own_message(self) -> None:
        self.use_ffmpeg(FAILED_FFMPEG)
        self.assertEqual(str(self.outcome(self.film)), "ffmpeg failed: encoder is missing")


if __name__ == "__main__":
    unittest.main()
