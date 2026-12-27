from __future__ import annotations

import base64
import json
import posixpath
import sys
from collections.abc import Callable, Sequence
from http import HTTPStatus
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import unquote, urlsplit

from reelskit.motion.animations import LIST_SCRIPT, Animations
from reelskit.motion.network import NetworkGuard
from reelskit.motion.spec import MotionSpec
from reelskit.project import params, theme
from reelskit.sound.cues import Cue

CHROMIUM_FIX = {"linux": "playwright install --with-deps chromium"}
CHROMIUM_FIX |= dict.fromkeys(("win32", "darwin"), "playwright install chromium")
NOT_INSTALLED = "Executable doesn't exist"
START_TIMEOUT_MS = 30_000
READY_TIMEOUT_MS = START_TIMEOUT_MS
SEEK_TIMEOUT_MS = 30_000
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
_SHAPE = "window.film = {...window.film, ...%s};"
_STARTED = "window.film?.seek !== undefined"
_READY = """limit => Promise.race([
  Promise.resolve(window.film.ready).then(() => true),
  new Promise((resolve) => setTimeout(resolve, limit, false)),
])"""
_REASON = """limit => Promise.race([
  Promise.resolve(window.film?.ready).then(() => '', (error) => error?.message ?? String(error)),
  new Promise((resolve) => setTimeout(resolve, limit, '')),
])"""
_DRAW_CLIPS = _READY.replace("window.film.ready", "window.filmClips.draw()")
_BROWSER_ARGS = ["--ignore-gpu-blocklist", "--force-color-profile=srgb"]
_WINDOWS_GPU_ARGS = ["--use-angle=d3d11", "--enable-gpu"]

type ClipCutter = Callable[["Camera"], str]


class MotionError(RuntimeError):
    """Raised when an animated film cannot be rendered."""


def _page_path(address: str, page: str) -> str:
    """Return the path of a file from the folder of the page, or the full address when it is on another server."""
    file, film = urlsplit(address), urlsplit(page)
    if (file.scheme, file.netloc) != (film.scheme, film.netloc):
        return address
    return posixpath.relpath(unquote(file.path), posixpath.dirname(unquote(film.path)))


def _refusal(response: Any) -> str:
    """Explain why the film server keeps a file closed. The path starts where reels runs, as in ``allow_folders``."""
    path = unquote(urlsplit(response.url).path).lstrip("/") or "/"
    return f"cannot load {path} (status {response.status}): {response.status_text}"


def _launch(playwright: Any, guard: NetworkGuard) -> Any:
    """Start the browser or name the command that repairs it on this system."""
    arguments = _BROWSER_ARGS + (_WINDOWS_GPU_ARGS if sys.platform == "win32" else []) + guard.browser_arguments
    try:
        return playwright.chromium.launch(args=arguments)
    except Exception as error:
        fix = CHROMIUM_FIX.get(sys.platform, CHROMIUM_FIX["linux"])
        if NOT_INSTALLED in str(error):
            raise MotionError(f"Chromium is not installed. Run: {fix}") from error
        raise MotionError(f"Chromium is installed but does not start. Run: {fix}\n{str(error)[-1500:]}") from error


class FilmBrowser:
    """Browser for the pages of one address. The network that ``motion.json`` allowed at its start stays the same."""

    def __init__(self, playwright: Any, url: str, allow_network: Sequence[str]) -> None:
        self.allow_network = tuple(allow_network)
        self.network = NetworkGuard(url, allow_network)
        self.chromium = _launch(playwright, self.network)

    def fits(self, spec: MotionSpec) -> bool:
        """Tell if the browser still runs and its network is the one of this film."""
        return self.allow_network == tuple(spec.allow_network) and bool(self.chromium.is_connected())

    def close_pages(self) -> None:
        for context in list(self.chromium.contexts):
            context.close()

    def close(self) -> None:
        self.chromium.close()


class Camera:
    """Headless browser tab that captures the film at arbitrary times.

    ``cut_clips`` is called when the page plays video clips. It returns the address of the folder with their pictures.
    A ``browser`` from outside stays open after the camera, for the next film.
    """

    _plays_clips = False

    def __init__(
        self,
        playwright: Any,
        url: str,
        spec: MotionSpec,
        scale: float = 1.0,
        cut_clips: ClipCutter | None = None,
        browser: FilmBrowser | None = None,
    ) -> None:
        self.errors: list[str] = []
        self._url = url
        self._missing: set[str] = set()
        self._unanswered: set[Any] = set()
        opened = browser or FilmBrowser(playwright, url, spec.allow_network)
        self._network, self._browser = opened.network, opened.chromium
        self.leave: Callable[[], None] = opened.close if browser is None else opened.close_pages
        try:
            self._start(url, spec, scale)
            if cut_clips is not None:
                self._start_clips(spec.fps, cut_clips)
        except Exception:
            self.leave()
            raise

    def _open_files(self) -> str:
        """Name the files that the page still waits for."""
        addresses = ", ".join(sorted({request.url for request in self._open_requests}))
        return f"Check the requests that are still open: {addresses}" if addresses else ""

    def _load(self, url: str) -> None:
        try:
            self._page.goto(url, timeout=START_TIMEOUT_MS)
        except Exception as error:
            reason = self._network.problem() or f"{str(error).partition('\n')[0]} {self._open_files()}".rstrip()
            raise MotionError(f"the film page did not start: {reason}") from error

    def _wait_until_ready(self) -> None:
        try:
            if self._page.evaluate(_READY, READY_TIMEOUT_MS):
                return
            hint = self._open_files() or "No request is open, so check the promises in ready"
            reason = f"window.film.ready did not finish within {READY_TIMEOUT_MS / 1000:g} s. {hint}"
        except Exception as error:
            reason = str(error)
        if not any(known in reason for known in self.errors):
            self.errors.append(reason)
        raise MotionError(reason)

    def _start(self, url: str, spec: MotionSpec, scale: float) -> None:
        viewport = {"width": spec.width, "height": spec.height}
        self._page = self._browser.new_page(viewport=viewport, device_scale_factor=scale)
        self._network.watch(self._page)
        self._page.on("request", self._unanswered.add)
        self._page.on("response", self._note_response)
        self._page.on("requestfailed", self._unanswered.discard)
        self._page.on("pageerror", lambda error: self.errors.append(str(error)))
        self._page.on("requestfailed", lambda request: self.errors.append(f"{request.url}: {request.failure}"))
        self._page.add_init_script(_WATCH_ERRORS)
        if brand := theme.page_script(Path.cwd()):
            self._page.add_init_script(brand)
        if spec.params:
            self._page.add_init_script(params.page_script(spec.params))
        shape = {**viewport, "ratio": spec.ratio.name}
        self._page.add_init_script(_SHAPE % json.dumps(shape))
        self._session = self._page.context.new_cdp_session(self._page)
        self._stop_animation_clock()
        self._open_requests: set[Any] = set()
        self._page.on("request", self._open_requests.add)
        self._page.on("requestfinished", self._open_requests.discard)
        self._page.on("requestfailed", self._open_requests.discard)
        self._load(url)
        self._hear_page()
        self._require_files("the film page did not start")
        try:
            self._page.wait_for_function(f"{_STARTED} || window.filmFailed", timeout=START_TIMEOUT_MS)
            self._page.evaluate(f"if (!({_STARTED})) throw new Error('window.film is missing')")
            self._wait_until_ready()
            self._page.evaluate("window.filmCues?.close()")
            self._free_animation_clock()
        except Exception as error:
            raise MotionError(f"the film page did not start: {self._explain() or error}") from error
        self._clip = {"x": 0, "y": 0, **viewport, "scale": scale}
        self._require_files("the film page did not start")

    def _stop_animation_clock(self) -> None:
        """Keep every animation of CSS at its start while the page loads, so that a short one is not over too early."""
        self._session.send("Animation.enable")
        self._session.send("Animation.setPlaybackRate", {"playbackRate": 0})

    def _free_animation_clock(self) -> None:
        """Let the clock run again in a page without ``createFilm``, which nobody else would do there."""
        if not self._page.evaluate("Boolean(window.filmAnimations)"):
            self._session.send("Animation.disable")

    def animations(self) -> Animations:
        """Return the names of the animations that were on the page at the moments drawn so far."""
        found = self._page.evaluate(LIST_SCRIPT)
        return Animations(frozenset(found["moved"]), frozenset(found["skipped"]))

    def _start_clips(self, fps: int, cut_clips: ClipCutter) -> None:
        self._plays_clips = self._page.evaluate("fps => Boolean(window.filmClips?.start(fps))", fps)
        if self._plays_clips:
            self._page.evaluate("folder => window.filmClips.open(folder)", cut_clips(self))

    def list_clips(self, times: Sequence[float]) -> list[dict[str, Any]]:
        """Go through the moments without a picture, so that the page names the clip pictures that they show."""
        for time in times:
            self._seek(time)
        clips: list[dict[str, Any]] = self._page.evaluate("window.filmClips.list()")
        return clips

    def _note_response(self, response: Any) -> None:
        self._unanswered.discard(response.request)
        if response.status >= 400:
            self._missing.add(response.url)
            path = _page_path(response.url, self._url)
            message = f"cannot load {path} (status {response.status})"
            if response.status == HTTPStatus.FORBIDDEN and path != response.url:
                message = _refusal(response)
            if posixpath.basename(path) != "favicon.ico" and message not in self.errors:
                self.errors.append(message)

    def _wait_for_answers(self) -> None:
        """Give the requests without an answer a moment, but only once."""
        deadline = monotonic() + ANSWER_TIMEOUT_MS / 1000
        while self._unanswered and monotonic() < deadline:
            self._page.wait_for_timeout(ANSWER_PAUSE_MS)
        self._unanswered.clear()

    def _require_files(self, failure: str) -> None:
        """Stop when the page reported an error."""
        self._wait_for_answers()
        if errors := self._explain():
            raise MotionError(f"{failure}: {errors}")

    def _hear_page(self) -> None:
        """Give the page time for its own message about a missing file, which says more than the status."""
        self._wait_for_answers()
        if not self.errors or self._network.problem():
            return
        reason = self._page.evaluate(_REASON, ANSWER_TIMEOUT_MS)
        if reason and not any(reason in known for known in self.errors):
            self.errors.append(reason)

    def _explain(self) -> str:
        """Join the errors. The browser reports a missing font or style twice, by its status and as a failed request.

        A blocked address is named alone, because the other errors of such a page usually follow from it.
        """
        errors = "; ".join(error for error in self.errors if error.partition(": net::")[0] not in self._missing)
        return self._network.problem() or errors

    def _seek(self, time: float) -> None:
        """Show one moment. Only Chrome itself can stop a page that never answers, so it gets the time limit."""
        player = "window.filmClips" if self._plays_clips else "window.film"
        command = {"expression": f"void {player}.seek({time})", "timeout": SEEK_TIMEOUT_MS}
        try:
            failure = self._session.send("Runtime.evaluate", command).get("exceptionDetails")
        except Exception as error:
            if "Execution was terminated" not in str(error):
                raise MotionError(f"the film page failed at {time:g} s: {error}") from error
            limit = f"needs more than {SEEK_TIMEOUT_MS // 1000} s to draw {time:g} s of the film"
            raise MotionError(f"the film page {limit}, look for an endless loop in its code") from error
        if failure:
            thrown = failure.get("exception", {})
            reason = thrown.get("description") or thrown.get("value") or failure["text"]
            raise MotionError(f"the film page failed at {time:g} s: {reason}")

    def _draw_clips(self, time: float) -> None:
        """Wait until every clip shows the decoded picture of this moment."""
        try:
            drawn = self._page.evaluate(_DRAW_CLIPS, SEEK_TIMEOUT_MS)
        except Exception as error:
            reason = str(error).partition("\n")[0].removeprefix("Page.evaluate: Error: ")
            raise MotionError(f"the film page failed at {time:g} s: {reason}") from error
        if not drawn:
            limit = f"more than {SEEK_TIMEOUT_MS // 1000} s"
            raise MotionError(f"the film page needs {limit} to load the clip pictures of {time:g} s")

    def _screenshot(self, time: float, options: dict[str, Any]) -> bytes:
        """Capture one moment. Chrome ignores the device scale here, so the clip sets the output size.

        Chrome sometimes refuses a single screenshot, so a refused one is taken again after a short pause.
        """
        self._seek(time)
        if self._plays_clips:
            self._draw_clips(time)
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

    def film_length(self) -> float | None:
        """Return the length that the page gives to the film, or None when it is not a number."""
        length: float | None = self._page.evaluate(
            "Number.isFinite(window.film.duration) ? window.film.duration : null"
        )
        return length

    def cues(self) -> tuple[Cue, ...]:
        """Return the sounds that the page asked for while it loaded, in the order of the film."""
        cues = [Cue(**cue) for cue in self._page.evaluate("window.filmCues?.list() ?? []")]
        return tuple(sorted(cues, key=lambda cue: cue.at))

    def ask(self, time: float, script: str, argument: Any = None) -> Any:
        """Show one moment and return what a script reads from the page, without taking a picture."""
        self._seek(time)
        try:
            answer = self._page.evaluate(script, argument)
        except Exception as error:
            raise MotionError(f"the film page cannot be read at {time:g} s: {error}") from error
        self._require_files(f"the film page failed at {time:g} s")
        return answer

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
        """Close the browser, or only the page in a shared one, and raise the first error reported by the page."""
        self.leave()
        if reason := self._network.problem() or next(iter(self.errors), ""):
            raise MotionError(reason)
