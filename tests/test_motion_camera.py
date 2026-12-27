import unittest
from collections.abc import Callable
from unittest import mock
from urllib.parse import urljoin

from reelskit.motion import camera as motion_camera
from reelskit.motion.animations import Animations
from reelskit.motion.camera import CAPTURE_ATTEMPTS, CHROMIUM_FIX, SEEK_TIMEOUT_MS, Camera, MotionError
from reelskit.motion.spec import MotionSpec
from reelskit.project.params import Value, page_script
from reelskit.sound.cues import Cue

PAGE = "http://127.0.0.1:5000/work/projects/demo/film/index.html"


class FakeCamera(Camera):
    """Camera without a browser. The picture changes only during the first second."""

    def __init__(self) -> None:
        self.shots: list[float] = []

    def shoot(self, time: float) -> bytes:
        self.shots.append(time)
        return str(min(time, 1.0)).encode()


class PageStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.playwright = mock.Mock()
        self.browser = self.playwright.chromium.launch.return_value
        self.page = self.browser.new_page.return_value

    def start(self, params: dict[str, Value] | None = None) -> Camera:
        spec = MotionSpec("film/index.html", 3, params=params or {})
        return Camera(self.playwright, "http://127.0.0.1:5000/film/index.html", spec)

    def emit(self, event: str, value: object) -> None:
        for name, listener in [call.args for call in self.page.on.call_args_list]:
            if name == event:
                listener(value)

    def test_page_gets_a_script_with_the_values_only_when_the_film_has_parameters(self) -> None:
        self.start()
        usual = self.page.add_init_script.call_args_list
        self.page.add_init_script.reset_mock()
        self.start({"price": 49})
        added = [call for call in self.page.add_init_script.call_args_list if call not in usual]
        self.assertEqual(added, [mock.call(page_script({"price": 49}))])

    def test_ready_that_never_ends_names_the_open_requests(self) -> None:
        requests = [mock.Mock(url=f"https://example.com/{name}.json") for name in ("slow", "loaded", "late")]

        def evaluate(script: str, limit: int = 0) -> bool:
            if "film.ready" in script:
                self.assertEqual(limit, 1500)
                for request in requests[:opened]:
                    self.emit("request", request)
                self.emit("requestfinished", requests[1])
            return False

        self.page.evaluate.side_effect = evaluate
        for opened, hint in (
            (0, "No request is open, so check the promises in ready"),
            (3, "Check the requests that are still open: https://example.com/late.json, https://example.com/slow.json"),
        ):
            with (
                self.subTest(opened=opened),
                mock.patch.object(motion_camera, "READY_TIMEOUT_MS", 1500),
                self.assertRaises(MotionError) as error,
            ):
                self.start()
            message = "the film page did not start: window.film.ready did not finish within 1.5 s. "
            self.assertEqual(str(error.exception), message + hint)

    def test_rejected_ready_keeps_its_reason_next_to_other_errors(self) -> None:
        def evaluate(script: str, limit: int = 0) -> None:
            if "film.ready" in script:
                for problem in problems:
                    self.emit("pageerror", problem)
                raise ValueError("Page.evaluate: Error: no data")

        self.page.evaluate.side_effect = evaluate
        for problems, expected in (
            ([], "Page.evaluate: Error: no data"),
            (["no data"], "no data"),
            (["bad scene"], "bad scene; Page.evaluate: Error: no data"),
        ):
            with self.subTest(problems=problems), self.assertRaises(MotionError) as error:
                self.start()
            self.assertEqual(str(error.exception), f"the film page did not start: {expected}")

    def test_page_that_does_not_load_names_the_open_requests(self) -> None:
        def goto(url: str, timeout: int) -> None:
            for request in requests:
                self.emit("request", request)
            raise ValueError("Page.goto: Timeout 30000ms exceeded.\nCall log:\n  - navigating")

        self.page.goto.side_effect = goto
        reason = "the film page did not start: Page.goto: Timeout 30000ms exceeded."
        script = mock.Mock(url="https://example.com/slow.js")
        for requests, expected in (
            ([], reason),
            ([script], f"{reason} Check the requests that are still open: https://example.com/slow.js"),
        ):
            with self.subTest(requests=requests), self.assertRaises(MotionError) as error:
                self.start()
            self.assertEqual(str(error.exception), expected)

    def test_cues_are_read_in_the_order_of_the_film(self) -> None:
        self.page.evaluate.return_value = [
            {"at": 2.5, "sound": "bell", "strength": 0.5},
            {"at": 1, "sound": "whoosh", "strength": 1},
        ]
        self.assertEqual(self.start().cues(), (Cue(1, "whoosh"), Cue(2.5, "bell", 0.5)))

    def test_page_knows_its_shape_before_it_runs(self) -> None:
        for name, width, height in (("9:16", 1080, 1920), ("16:9", 1920, 1080)):
            self.page.add_init_script.reset_mock()
            Camera(self.playwright, PAGE, MotionSpec("film/index.html", 3, width=width, height=height))
            scripts = [call.args[0] for call in self.page.add_init_script.call_args_list]
            with self.subTest(name):
                shape = f'{{"width": {width}, "height": {height}, "ratio": "{name}"}}'
                self.assertIn(f"window.film = {{...window.film, ...{shape}}};", scripts)
                self.assertEqual(self.browser.new_page.call_args.kwargs["viewport"], {"width": width, "height": height})

    def test_browser_is_closed_after_every_failed_start(self) -> None:
        self.start()
        self.browser.close.assert_not_called()
        for step in (
            self.browser.new_page,
            self.page.goto,
            self.page.evaluate,
            self.page.wait_for_function,
            self.page.context.new_cdp_session,
        ):
            with self.subTest(step=step), mock.patch.object(step, "side_effect", ValueError("no page")):
                self.assertRaisesRegex(Exception, "no page", self.start)
                self.browser.close.assert_called_once_with()
            self.browser.close.reset_mock()


class BrowserTests(unittest.TestCase):
    def start(self, system: str, message: str) -> str:
        playwright = mock.Mock()
        playwright.chromium.launch.side_effect = Exception(message)
        with mock.patch("sys.platform", system), self.assertRaises(MotionError) as caught:
            Camera(playwright, "http://127.0.0.1", MotionSpec("a.html", 1))
        return str(caught.exception)

    def test_missing_browser_gives_the_command_for_each_system(self) -> None:
        for system, fix in (*CHROMIUM_FIX.items(), ("freebsd", CHROMIUM_FIX["linux"])):
            with self.subTest(system=system):
                message = self.start(system, "BrowserType.launch: Executable doesn't exist at .../chrome")
                self.assertEqual(message, f"Chromium is not installed. Run: {fix}")

    def test_browser_that_does_not_start_keeps_the_reason(self) -> None:
        message = self.start("linux", "BrowserType.launch: Host system is missing dependencies")
        self.assertIn("does not start. Run: playwright install --with-deps chromium", message)
        self.assertIn("Host system is missing dependencies", message)


class ExposureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camera = FakeCamera()

    def test_moving_frame_keeps_every_sample_in_order(self) -> None:
        self.assertEqual(self.camera.expose([0.1, 0.2, 0.3, 0.4]), [b"0.1", b"0.2", b"0.3", b"0.4"])
        self.assertEqual(sorted(self.camera.shots), [0.1, 0.2, 0.3, 0.4])

    def test_still_frame_is_captured_only_twice(self) -> None:
        self.assertEqual(self.camera.expose([2.0, 2.1, 2.2, 2.3]), [b"1.0"] * 4)
        self.assertEqual(self.camera.shots, [2.0, 2.3])

    def test_single_sample_is_captured_once(self) -> None:
        self.assertEqual(self.camera.expose([0.5]), [b"0.5"])


class MissingFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.playwright = mock.Mock()
        self.page = self.playwright.chromium.launch.return_value.new_page.return_value
        self.page.context.new_cdp_session.return_value.send.return_value = {"data": "b2s="}

    def camera(self) -> Camera:
        return Camera(self.playwright, PAGE, MotionSpec("work/projects/demo/film/index.html", 3))

    def emit(self, event: str, value: object) -> None:
        for name, listener in [call.args for call in self.page.on.call_args_list]:
            if name == event:
                listener(value)

    def ask(self, address: str) -> mock.Mock:
        request = mock.Mock(url=urljoin(PAGE, address), failure="net::ERR_ABORTED")
        self.emit("request", request)
        return request

    def answer(self, request: mock.Mock, status: int) -> None:
        self.emit("response", mock.Mock(url=request.url, status=status, status_text="the reason", request=request))

    def test_all_missing_files_are_named_once_before_the_film_starts(self) -> None:
        def load(url: str, timeout: int) -> None:
            for address, status in (
                ("index.html", 200),
                ("missing.png?v=1", 404),
                ("missing.png?v=2", 404),
                ("missing.png%20(1).png", 404),
                ("scenes/Zdj%C4%99cie%201.png", 404),
                ("../../../brand/%C5%BC/logo.svg?v=1", 403),
                ("/", 403),
                ("https://example.com/css?family=None", 400),
                ("https://example.com/logo.svg", 403),
            ):
                self.answer(self.ask(address), status)
            font = self.ask("none.woff2")
            self.answer(font, 404)
            self.emit("requestfailed", font)
            self.emit("requestfailed", self.ask("https://example.com/cut.js"))

        self.page.goto.side_effect = load
        self.page.evaluate.return_value = "the page needs a player"
        with self.assertRaises(MotionError) as error:
            self.camera()
        self.assertEqual(
            str(error.exception).removeprefix("the film page did not start: ").split("; "),
            [
                "cannot load missing.png (status 404)",
                "cannot load missing.png (1).png (status 404)",
                "cannot load scenes/Zdjęcie 1.png (status 404)",
                "cannot load work/brand/ż/logo.svg (status 403): the reason",
                "cannot load / (status 403): the reason",
                "cannot load https://example.com/css?family=None (status 400)",
                "cannot load https://example.com/logo.svg (status 403)",
                "cannot load none.woff2 (status 404)",
                "https://example.com/cut.js: net::ERR_ABORTED",
                "the page needs a player",
            ],
        )
        self.page.wait_for_function.assert_not_called()

    def test_missing_page_icon_and_good_files_are_no_error(self) -> None:
        camera = self.camera()
        for address, status in (("/favicon.ico", 404), ("favicon.ico?v=1", 404), ("a.png", 200), ("b.png", 304)):
            self.answer(self.ask(address), status)
        self.assertEqual(camera.shoot(1), b"ok")
        camera.close()

    def test_missing_file_explains_why_the_page_is_not_ready(self) -> None:
        def evaluate(script: str, *_: object) -> None:
            if "window.film.ready" in script:
                font = self.ask("../assets/none.woff2")
                self.answer(font, 404)
                self.emit("requestfailed", font)
                raise ValueError("A network error occurred.")

        self.page.evaluate.side_effect = evaluate
        with self.assertRaisesRegex(
            MotionError, r"did not start: cannot load \.\./assets/none\.woff2 \(status 404\)(?!.*net::)"
        ):
            self.camera()

    def test_file_of_a_later_scene_stops_the_film_at_its_moment(self) -> None:
        camera = self.camera()
        self.assertEqual(camera.shoot(1), b"ok")
        late = self.ask("late.png")
        self.page.wait_for_timeout.side_effect = lambda pause: self.answer(late, 404)
        with self.assertRaisesRegex(
            MotionError, r"^the film page failed at 1\.5 s: cannot load late\.png \(status 404\)$"
        ):
            camera.photograph(1.5)

    def test_request_without_an_answer_is_waited_for_once(self) -> None:
        camera = self.camera()
        self.ask("https://example.com/silent.json")
        with mock.patch.object(motion_camera, "ANSWER_TIMEOUT_MS", 20):
            self.assertEqual(camera.shoot(1), b"ok")
        self.page.wait_for_timeout.assert_called()
        self.page.wait_for_timeout.reset_mock()
        self.assertEqual(camera.shoot(1.5), b"ok")
        self.page.wait_for_timeout.assert_not_called()


class BlockedAddressTests(unittest.TestCase):
    """A blocked address causes other errors on the page, and only the address is worth reading."""

    def setUp(self) -> None:
        self.playwright = mock.Mock()
        self.page = self.playwright.chromium.launch.return_value.new_page.return_value
        self.page.context.new_cdp_session.return_value.send.return_value = {"data": "b2s="}

    def camera(self, *allowed: str) -> Camera:
        spec = MotionSpec("work/projects/demo/film/index.html", 3, allow_network=allowed)
        return Camera(self.playwright, PAGE, spec)

    def ask(self, *_: object, **__: object) -> None:
        request = mock.Mock(url="https://fonts.example/a.woff2", resource_type="font", failure="net::ERR_FAILED")
        self.page.context.on.call_args.args[1](request)
        for name, listener in [call.args for call in self.page.on.call_args_list]:
            if name == "requestfailed":
                listener(request)

    def ask_and_fail(self, *_: object, **__: object) -> None:
        self.ask()
        raise ValueError("A network error occurred.")

    def assert_only_the_address(self, error: MotionError, start: str) -> None:
        self.assertTrue(str(error).startswith(f"{start}blocked https://fonts.example/a.woff2 (download"), error)
        self.assertNotIn("net::", str(error))
        self.assertNotIn("network error", str(error))

    def test_address_explains_every_way_a_page_fails_to_start(self) -> None:
        for step, effect in (
            ("goto", self.ask),
            ("goto", self.ask_and_fail),
            ("wait_for_function", self.ask_and_fail),
            ("evaluate", self.ask_and_fail),
            ("evaluate", self.ask),
        ):
            with self.subTest(step=step, effect=effect.__name__):
                self.setUp()
                self.page.configure_mock(**{f"{step}.side_effect": effect})
                with self.assertRaises(MotionError) as error:
                    self.camera()
                self.assert_only_the_address(error.exception, "the film page did not start: ")

    def test_address_of_a_later_scene_stops_the_film_at_its_moment(self) -> None:
        camera = self.camera()
        self.assertEqual(camera.shoot(1), b"ok")
        self.ask()
        with self.assertRaises(MotionError) as error:
            camera.shoot(1.5)
        self.assert_only_the_address(error.exception, "the film page failed at 1.5 s: ")

    def test_address_asked_for_at_the_very_end_is_still_an_error(self) -> None:
        camera = self.camera()
        self.ask()
        with self.assertRaises(MotionError) as error:
            camera.close()
        self.assert_only_the_address(error.exception, "")

    def test_browser_starts_with_the_block_and_the_allowed_addresses(self) -> None:
        self.camera("https://example.com").close()
        arguments = self.playwright.chromium.launch.call_args.kwargs["args"]
        self.assertIn("--proxy-bypass-list=<-loopback>;127.0.0.1:5000;example.com:443", arguments)


class RefusedScreenshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camera = Camera.__new__(Camera)
        self.camera.errors, self.camera._unanswered = [], set()
        self.camera._network = mock.Mock(**{"problem.return_value": ""})
        self.page, self.session = mock.Mock(), mock.Mock()
        self.camera._page, self.camera._session, self.camera._clip = self.page, self.session, {}
        self.seek = self.enterContext(mock.patch.object(self.camera, "_seek"))

    def test_refused_screenshot_is_taken_again(self) -> None:
        self.session.send.side_effect = [Exception("Unable to capture screenshot"), {"data": "b2s="}]
        self.assertEqual(self.camera.shoot(1), b"ok")
        self.seek.assert_called_once_with(1)

    def test_lasting_refusal_is_explained(self) -> None:
        self.session.send.side_effect = Exception("Unable to capture screenshot")
        with self.assertRaisesRegex(MotionError, "cannot capture 1.5 s of the film: Unable"):
            self.camera.photograph(1.5)
        self.assertEqual(self.session.send.call_count, CAPTURE_ATTEMPTS)

    def test_page_that_fails_during_the_film_is_not_captured(self) -> None:
        self.seek.side_effect = MotionError("the film page failed at 2 s")
        with self.assertRaisesRegex(MotionError, "failed at 2 s"):
            self.camera.shoot(2)
        self.session.send.assert_not_called()


class FailedRequestTests(unittest.TestCase):
    def test_stopped_video_download_is_not_an_error(self) -> None:
        camera = Camera.__new__(Camera)
        camera.errors = []
        requests = (
            ("media", "net::ERR_ABORTED", "clip.webm"),
            ("media", "net::ERR_FAILED", "broken.webm"),
            ("image", "net::ERR_ABORTED", "logo.png"),
        )
        for kind, failure, name in requests:
            camera._note_failure(mock.Mock(resource_type=kind, failure=failure, url=f"http://127.0.0.1/{name}"))
        expected = ["http://127.0.0.1/broken.webm: net::ERR_FAILED", "http://127.0.0.1/logo.png: net::ERR_ABORTED"]
        self.assertEqual(camera.errors, expected)


class SeekTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camera = Camera.__new__(Camera)
        self.camera._session = self.session = mock.Mock()

    def test_page_gets_the_moment_and_a_time_limit(self) -> None:
        self.session.send.return_value = {"result": {"type": "undefined"}}
        self.camera._seek(1.25)
        command = {"expression": "void window.film.seek(1.25)", "timeout": SEEK_TIMEOUT_MS}
        self.session.send.assert_called_once_with("Runtime.evaluate", command)

    def test_error_of_the_page_is_explained(self) -> None:
        for thrown, reason in (
            ({"exception": {"description": "ReferenceError: card is not defined"}}, "ReferenceError: card is not"),
            ({"exception": {"type": "string", "value": "no card"}}, "no card"),
            ({}, "Uncaught"),
        ):
            self.session.send.return_value = {"result": {}, "exceptionDetails": {"text": "Uncaught"} | thrown}
            with self.subTest(reason), self.assertRaisesRegex(MotionError, f"failed at 2 s: {reason}"):
                self.camera._seek(2)

    def test_endless_loop_is_named(self) -> None:
        self.session.send.side_effect = Exception("Protocol error (Runtime.evaluate): Execution was terminated")
        with self.assertRaisesRegex(MotionError, "needs more than 30 s to draw 2 s of the film, look for an endless"):
            self.camera._seek(2)

    def test_closed_browser_keeps_its_own_message(self) -> None:
        self.session.send.side_effect = Exception("Target closed")
        with self.assertRaisesRegex(MotionError, "failed at 2 s: Target closed"):
            self.camera._seek(2)


class ClipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.playwright = mock.Mock()
        self.page = self.playwright.chromium.launch.return_value.new_page.return_value
        self.session = self.page.context.new_cdp_session.return_value
        self.session.send.return_value = {"data": "b2s="}
        self.page.evaluate.side_effect = self.evaluate
        self.plays, self.drawn = True, True
        self.calls: list[str] = []

    def evaluate(self, script: str, *values: object) -> object:
        for name, answer in (("start", self.plays), ("open", None), ("list", [{"path": "/a.mp4"}]), ("draw", None)):
            if f"filmClips.{name}(" in script or f"filmClips?.{name}(" in script:
                self.calls.append(" ".join(map(str, (name, *values))))
                return self.drawn if name == "draw" else answer
        return True

    def camera(self, cut: Callable[[Camera], str] = lambda _: "/cache") -> Camera:
        return Camera(self.playwright, PAGE, MotionSpec("work/projects/demo/film/index.html", 3), cut_clips=cut)

    def test_pictures_are_drawn_between_the_seek_and_the_screenshot(self) -> None:
        def send(name: str, _: object) -> dict[str, str]:
            self.calls.append(name)
            return {"data": "b2s="}

        camera = self.camera()
        self.session.send.reset_mock()
        self.session.send.side_effect = send
        self.assertEqual(camera.shoot(1), b"ok")
        self.assertEqual(
            self.calls, ["start 30", "open /cache", "Runtime.evaluate", "draw 30000", "Page.captureScreenshot"]
        )
        command = {"expression": "void window.filmClips.seek(1)", "timeout": SEEK_TIMEOUT_MS}
        self.assertEqual(self.session.send.call_args_list[0].args, ("Runtime.evaluate", command))

    def test_film_without_clips_is_captured_as_before(self) -> None:
        self.plays = False
        cut = mock.Mock()
        camera = self.camera(cut)
        self.session.send.reset_mock()
        self.assertEqual(camera.shoot(1), b"ok")
        cut.assert_not_called()
        self.assertEqual(self.calls, ["start 30"])
        self.assertEqual(self.session.send.call_args_list[0].args[1]["expression"], "void window.film.seek(1)")

    def test_moments_are_listed_without_a_screenshot(self) -> None:
        self.camera(lambda camera: camera.list_clips([0.5, 1.0])[0]["path"])
        self.assertEqual(self.calls, ["start 30", "list", "open /a.mp4"])
        self.assertEqual(
            [call.args[0] for call in self.session.send.call_args_list],
            ["Animation.enable", "Animation.setPlaybackRate", *["Runtime.evaluate"] * 2],
        )

    def test_picture_that_does_not_load_stops_the_film(self) -> None:
        camera = self.camera()
        self.drawn = False
        with self.assertRaisesRegex(MotionError, r"needs more than 30 s to load the clip pictures of 1\.5 s"):
            camera.shoot(1.5)
        self.page.evaluate.side_effect = Exception("Page.evaluate: Error: no picture\n    at draw (clip.js:50)")
        with self.assertRaisesRegex(MotionError, r"^the film page failed at 2 s: no picture$"):
            camera.shoot(2)

    def test_browser_is_closed_when_the_cut_fails(self) -> None:
        self.assertRaisesRegex(
            MotionError, "no file", self.camera, mock.Mock(side_effect=MotionError("there is no file a.mp4"))
        )
        self.playwright.chromium.launch.return_value.close.assert_called_once_with()


class AnimationClockTests(unittest.TestCase):
    """The clock of the browser stands still from the start, or a short animation is over before the first frame."""

    def setUp(self) -> None:
        self.playwright = mock.Mock()
        self.page = self.playwright.chromium.launch.return_value.new_page.return_value
        self.commands: list[object] = []
        self.page.goto.side_effect = lambda *_, **__: self.commands.append("load")
        self.page.context.new_cdp_session.return_value.send.side_effect = lambda *command: self.commands.append(command)
        self.moved = True

    def camera(self) -> Camera:
        self.page.evaluate.side_effect = lambda script, *_: self.moved if "filmAnimations" in script else True
        return Camera(self.playwright, PAGE, MotionSpec("work/projects/demo/film/index.html", 3))

    def test_clock_stops_before_the_page_loads_and_runs_only_for_a_page_that_moves_itself(self) -> None:
        stopped = [("Animation.enable",), ("Animation.setPlaybackRate", {"playbackRate": 0}), "load"]
        for self.moved, expected in ((True, stopped), (False, [*stopped, ("Animation.disable",)])):
            with self.subTest(moved=self.moved):
                self.commands.clear()
                self.camera()
                self.assertEqual(self.commands, expected)

    def test_names_of_the_animations_come_from_the_page(self) -> None:
        camera = self.camera()
        self.page.evaluate.side_effect = [{"moved": ["drop", "spin"], "skipped": ["color"]}]
        self.assertEqual(camera.animations(), Animations(frozenset({"drop", "spin"}), frozenset({"color"})))


class QuestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camera = Camera.__new__(Camera)
        self.camera.errors, self.camera._unanswered, self.camera._missing = [], set(), set()
        self.camera._network = mock.Mock(**{"problem.return_value": ""})
        self.camera._page = self.page = mock.Mock()
        self.seek = self.enterContext(mock.patch.object(self.camera, "_seek"))

    def test_script_reads_the_page_at_the_moment(self) -> None:
        self.page.evaluate.return_value = ["Order today"]
        self.assertEqual(self.camera.ask(1.5, "limit => []", 0.1), ["Order today"])
        self.seek.assert_called_once_with(1.5)
        self.page.evaluate.assert_called_once_with("limit => []", 0.1)

    def test_script_that_fails_names_the_moment(self) -> None:
        self.page.evaluate.side_effect = Exception("Target closed")
        with self.assertRaisesRegex(MotionError, "cannot be read at 2 s: Target closed"):
            self.camera.ask(2, "() => 1")

    def test_missing_file_stops_the_reading(self) -> None:
        self.camera.errors = ["cannot load late.png (status 404)"]
        with self.assertRaisesRegex(MotionError, r"failed at 2 s: cannot load late\.png"):
            self.camera.ask(2, "() => 1")


if __name__ == "__main__":
    unittest.main()
