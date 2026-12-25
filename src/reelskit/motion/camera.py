from __future__ import annotations

import base64
import posixpath
import sys
from collections.abc import Sequence
from time import monotonic
from typing import Any
from urllib.parse import unquote, urlsplit

from reelskit.motion.spec import MotionSpec

START_TIMEOUT_MS = 30_000
JPEG_QUALITY = 96
CAPTURE_ATTEMPTS = 5
CAPTURE_PAUSE_MS = 200
ANSWER_TIMEOUT_MS = 5_000
ANSWER_PAUSE_MS = 10
_WATCH_ERRORS = """
for (const type of ['error', 'unhandledrejection']) {
  addEventListener(type, (event) => { window.filmFailed ||= event instanceof ErrorEvent || type !== 'error' });
}
"""
_BROWSER_ARGS = ["--ignore-gpu-blocklist", "--force-color-profile=srgb"]
_WINDOWS_GPU_ARGS = ["--use-angle=d3d11", "--enable-gpu"]


class MotionError(RuntimeError):
    """Raised when an animated film cannot be rendered."""


def _page_path(address: str, page: str) -> str:
    """Return the path of a file from the folder of the page, or the full address when it is on another server."""
    file, film = urlsplit(address), urlsplit(page)
    if (file.scheme, file.netloc) != (film.scheme, film.netloc):
        return address
    return posixpath.relpath(unquote(file.path), posixpath.dirname(unquote(film.path)))


class Camera:
    """Headless browser tab that captures the film at arbitrary times."""

    def __init__(self, playwright: Any, url: str, spec: MotionSpec, scale: float = 1.0) -> None:
        arguments = _BROWSER_ARGS + (_WINDOWS_GPU_ARGS if sys.platform == "win32" else [])
        self.errors: list[str] = []
        self._url = url
        self._missing: set[str] = set()
        self._unanswered: set[Any] = set()
        self._browser = playwright.chromium.launch(args=arguments)
        viewport = {"width": spec.width, "height": spec.height}
        self._page = self._browser.new_page(viewport=viewport, device_scale_factor=scale)
        self._page.on("request", self._unanswered.add)
        self._page.on("response", self._note_response)
        self._page.on("requestfailed", self._unanswered.discard)
        self._page.on("pageerror", lambda error: self.errors.append(str(error)))
        self._page.on("requestfailed", lambda request: self.errors.append(f"{request.url}: {request.failure}"))
        self._page.add_init_script(_WATCH_ERRORS)
        self._page.goto(url, timeout=START_TIMEOUT_MS)
        self._require_files("the film page did not start")
        try:
            self._page.wait_for_function("window.film !== undefined || window.filmFailed", timeout=START_TIMEOUT_MS)
            self._page.evaluate("if (window.film === undefined) throw new Error('window.film is missing')")
            self._page.evaluate("window.film.ready")
        except Exception as error:
            raise MotionError(f"the film page did not start: {self._explain() or error}") from error
        self._clip = {"x": 0, "y": 0, **viewport, "scale": scale}
        self._session = self._page.context.new_cdp_session(self._page)
        self._require_files("the film page did not start")

    def _note_response(self, response: Any) -> None:
        self._unanswered.discard(response.request)
        if response.status >= 400:
            self._missing.add(response.url)
            path = _page_path(response.url, self._url)
            message = f"cannot load {path} (status {response.status})"
            if posixpath.basename(path) != "favicon.ico" and message not in self.errors:
                self.errors.append(message)

    def _require_files(self, failure: str) -> None:
        """Stop when the page reported an error. Requests without an answer yet get a moment, but only once."""
        deadline = monotonic() + ANSWER_TIMEOUT_MS / 1000
        while self._unanswered and monotonic() < deadline:
            self._page.wait_for_timeout(ANSWER_PAUSE_MS)
        self._unanswered.clear()
        if errors := self._explain():
            raise MotionError(f"{failure}: {errors}")

    def _explain(self) -> str:
        """Join the errors. The browser reports a missing font or style twice, by its status and as a failed request."""
        return "; ".join(error for error in self.errors if error.partition(": net::")[0] not in self._missing)

    def _screenshot(self, time: float, options: dict[str, Any]) -> bytes:
        """Capture one moment. Chrome ignores the device scale here, so the clip sets the output size.

        Chrome sometimes refuses a single screenshot, so a refused one is taken again after a short pause.
        """
        try:
            self._page.evaluate("t => { window.film.seek(t) }", time)
        except Exception as error:
            raise MotionError(f"the film page failed at {time:g} s: {error}") from error
        for attempt in range(1, CAPTURE_ATTEMPTS + 1):
            try:
                answer = self._session.send("Page.captureScreenshot", options | {"clip": self._clip})
            except Exception as error:
                if attempt == CAPTURE_ATTEMPTS:
                    raise MotionError(f"the browser cannot capture {time:g} s of the film: {error}") from error
                self._page.wait_for_timeout(CAPTURE_PAUSE_MS)
            else:
                self._require_files(f"the film page failed at {time:g} s")
                return base64.b64decode(answer["data"])
        raise AssertionError("unreachable")

    def shoot(self, time: float) -> bytes:
        return self._screenshot(time, {"format": "jpeg", "quality": JPEG_QUALITY, "optimizeForSpeed": True})

    def photograph(self, time: float) -> bytes:
        """Capture one moment as a lossless PNG."""
        return self._screenshot(time, {"format": "png"})

    def expose(self, times: Sequence[float]) -> list[bytes]:
        """Capture the samples of one frame. Equal first and last samples mean that nothing moves in between."""
        first = self.shoot(times[0])
        if len(times) == 1:
            return [first]
        last = self.shoot(times[-1])
        if first == last:
            return [first] * len(times)
        return [first, *map(self.shoot, times[1:-1]), last]

    def close(self) -> None:
        """Close the browser and raise the first error reported by the page."""
        self._browser.close()
        if self.errors:
            raise MotionError(self.errors[0])
