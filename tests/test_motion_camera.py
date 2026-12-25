import unittest
from unittest import mock
from urllib.parse import urljoin

from reelskit.motion import camera as motion_camera
from reelskit.motion.camera import CAPTURE_ATTEMPTS, Camera, MotionError
from reelskit.motion.spec import MotionSpec

PAGE = "http://127.0.0.1:5000/work/projects/demo/film/index.html"


class FakeCamera(Camera):
    """Camera without a browser. The picture changes only during the first second."""

    def __init__(self) -> None:
        self.shots: list[float] = []

    def shoot(self, time: float) -> bytes:
        self.shots.append(time)
        return str(min(time, 1.0)).encode()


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
        self.emit("response", mock.Mock(url=request.url, status=status, request=request))

    def test_all_missing_files_are_named_once_before_the_film_starts(self) -> None:
        def load(url: str, timeout: int) -> None:
            for address, status in (
                ("index.html", 200),
                ("missing.png?v=1", 404),
                ("missing.png?v=2", 404),
                ("missing.png%20(1).png", 404),
                ("scenes/Zdj%C4%99cie%201.png", 404),
                ("../../../assets/logo.svg", 403),
                ("https://example.com/css?family=None", 400),
            ):
                self.answer(self.ask(address), status)
            font = self.ask("none.woff2")
            self.answer(font, 404)
            self.emit("requestfailed", font)
            self.emit("requestfailed", self.ask("https://example.com/cut.js"))

        self.page.goto.side_effect = load
        with self.assertRaises(MotionError) as error:
            self.camera()
        self.assertEqual(
            str(error.exception).removeprefix("the film page did not start: ").split("; "),
            [
                "cannot load missing.png (status 404)",
                "cannot load missing.png (1).png (status 404)",
                "cannot load scenes/Zdjęcie 1.png (status 404)",
                "cannot load ../../../assets/logo.svg (status 403)",
                "cannot load https://example.com/css?family=None (status 400)",
                "cannot load none.woff2 (status 404)",
                "https://example.com/cut.js: net::ERR_ABORTED",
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


class RefusedScreenshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camera = Camera.__new__(Camera)
        self.camera.errors, self.camera._unanswered = [], set()
        self.page, self.session = mock.Mock(), mock.Mock()
        self.camera._page, self.camera._session, self.camera._clip = self.page, self.session, {}

    def test_refused_screenshot_is_taken_again(self) -> None:
        self.session.send.side_effect = [Exception("Unable to capture screenshot"), {"data": "b2s="}]
        self.assertEqual(self.camera.shoot(1), b"ok")
        self.page.evaluate.assert_called_once()

    def test_lasting_refusal_is_explained(self) -> None:
        self.session.send.side_effect = Exception("Unable to capture screenshot")
        with self.assertRaisesRegex(MotionError, "cannot capture 1.5 s of the film: Unable"):
            self.camera.photograph(1.5)
        self.assertEqual(self.session.send.call_count, CAPTURE_ATTEMPTS)

    def test_page_that_fails_during_the_film_is_explained(self) -> None:
        self.page.evaluate.side_effect = Exception("card is not defined")
        with self.assertRaisesRegex(MotionError, "failed at 2 s: card is not defined"):
            self.camera.shoot(2)
        self.session.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
