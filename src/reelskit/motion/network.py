"""Keeps a film page away from every address except the film itself and the ones that ``motion.json`` allows."""

from __future__ import annotations

import contextlib
import json
import re
import threading
import weakref
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler
from mimetypes import guess_type
from typing import Any, cast, override
from urllib.parse import urlsplit

from reelskit.loopback import LoopbackServer

DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}
POLL_S = 0.2
SETTLE_MS = 200
NAMED_ADDRESSES = 5
ADDRESS_LENGTH = 120
_ORIGIN = re.compile(
    r"https?://(?:[a-z0-9_-]+(?:\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\])(?::[1-9][0-9]*)?", re.IGNORECASE | re.ASCII
)
_ASSETS = "download it to work/assets/{} and run reels assets scan"
_FIXES = {
    "font": _ASSETS.format("fonts"),
    "image": _ASSETS.format("photos"),
    "audio": _ASSETS.format("music"),
    "media": _ASSETS.format("video"),
} | dict.fromkeys(("script", "stylesheet", "fetch", "xhr"), "save it next to the film page")
_NO_FILE = "remove it from the page"


def _is_origin(address: str) -> bool:
    with contextlib.suppress(ValueError):
        return _ORIGIN.fullmatch(address) is not None and urlsplit(address).port != 0
    return False


def address_problems(addresses: Sequence[str]) -> list[str]:
    """Check ``allow_network``. A path or a wildcard would promise a limit that the browser cannot keep."""
    return [
        f"motion.json: allow_network item {index} must be only a scheme and a host, such as https://example.com, "
        f"not {address}"
        for index, address in enumerate(addresses, 1)
        if not _is_origin(address)
    ]


def _place(address: str) -> str | None:
    """Return the host and port behind an address, or None for one inside the browser, such as ``blob:``."""
    parts = urlsplit(address)
    if parts.scheme not in DEFAULT_PORTS:
        return None
    host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
    return f"{host}:{parts.port or DEFAULT_PORTS[parts.scheme]}"


def _origin(address: str) -> str:
    """Return the form for ``allow_network``. A WebSocket belongs to the web address with the same host and port."""
    parts = urlsplit(address)
    return f"{parts.scheme.replace('ws', 'http')}://{parts.netloc.rpartition('@')[2]}"


def _full_address(target: str) -> str:
    """Complete what the proxy was asked for. For an encrypted request or a WebSocket that is only a host and port."""
    if "://" in target:
        return target
    host, _, port = target.rpartition(":")
    return {"80": f"http://{host}", "443": f"https://{host}"}.get(port, f"https://{target}")


def _kind(address: str, reported: str) -> str:
    """Correct the kind that the browser reports: music counts as media, and online fonts start with a stylesheet."""
    if reported == "media" and (guess_type(urlsplit(address).path)[0] or "").startswith("audio/"):
        return "audio"
    return "font" if reported == "stylesheet" and "font" in address else reported


class _Refusal(BaseHTTPRequestHandler):
    timeout = 5

    @override
    def handle(self) -> None:
        """Stay quiet when the browser closes before it has read the answer."""
        with contextlib.suppress(ConnectionError):
            super().handle()

    @override
    def parse_request(self) -> bool:
        """Refuse a request as soon as its address is known, whatever its method is."""
        if super().parse_request():
            cast("_RefusingProxy", self.server).targets.append(self.path)
            self.send_error(403)
        return False

    @override
    def log_message(self, format: str, *args: object) -> None:
        return


class _RefusingProxy(LoopbackServer):
    daemon_threads = True
    timeout = POLL_S

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Refusal)
        self.targets: list[str] = []


def _refuse_while_needed(proxy: _RefusingProxy, guard: weakref.ref[NetworkGuard]) -> None:
    """Answer the browser as long as its guard is in use, so the proxy also ends after a failed or stopped render."""
    with proxy:
        while guard() is not None:
            proxy.handle_request()


class NetworkGuard:
    """Blocks and explains what a film page asks for outside the film.

    The browser gets a proxy that refuses everything, and only the film and the allowed addresses go around it. The
    block therefore also holds for redirects, workers and popups, and costs nothing for the files of the film. Names
    are not looked up and UDP is closed, because both would leave the computer without the proxy.
    """

    def __init__(self, page: str, allowed: Sequence[str]) -> None:
        self._allowed = list(allowed)
        self._open = {place for address in (page, *allowed) if (place := _place(address))}
        self._asked: dict[str, str] = {}
        self._page: Any = None
        self._proxy = _RefusingProxy()
        threading.Thread(target=_refuse_while_needed, args=(self._proxy, weakref.ref(self)), daemon=True).start()

    @property
    def browser_arguments(self) -> list[str]:
        """Start options for Chromium. It keeps its own exception for loopback addresses unless that is taken away."""
        hosts = sorted({place.rpartition(":")[0].strip("[]") for place in self._open})
        return [
            f"--proxy-server=http://127.0.0.1:{self._proxy.server_port}",
            f"--proxy-bypass-list={';'.join(['<-loopback>', *sorted(self._open)])}",
            f"--host-resolver-rules={', '.join(['MAP * ~NOTFOUND', *(f'EXCLUDE {host}' for host in hosts)])}",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        ]

    def watch(self, page: Any) -> None:
        """Learn the full addresses from the page. The proxy knows only the host of an encrypted request.

        A new page in the same browser starts without the blocked addresses of the page before.
        """
        self._page = page
        self._asked.clear()
        self._proxy.targets.clear()
        page.context.on("request", lambda request: self._note(request.url, request.resource_type))
        page.on("websocket", lambda socket: self._note(socket.url, "websocket"))

    def _note(self, address: str, kind: str) -> None:
        place = _place(address)
        if place is not None and place not in self._open:
            self._asked.setdefault(address, kind)

    def _only_seen_by_proxy(self) -> dict[str, str]:
        known = {_place(address) for address in self._asked}
        addresses = map(_full_address, list(self._proxy.targets))
        return {address: "" for address in addresses if _place(address) not in known}

    def problem(self) -> str:
        """Explain every blocked address in one message, or return an empty text."""
        if self._only_seen_by_proxy():
            with contextlib.suppress(Exception):
                self._page.wait_for_timeout(SETTLE_MS)
        blocked = self._asked | self._only_seen_by_proxy()
        return self._explain(blocked) if blocked else ""

    def _explain(self, blocked: dict[str, str]) -> str:
        """Name the addresses, together when they have the same fix, and the exact entry that allows them."""
        fixes: dict[str, list[str]] = {}
        for address, kind in list(blocked.items())[:NAMED_ADDRESSES]:
            fixes.setdefault(_FIXES.get(_kind(address, kind), _NO_FILE), []).append(address[:ADDRESS_LENGTH])
        named = [f"{', '.join(addresses)} ({fix})" for fix, addresses in fixes.items()]
        if (more := len(blocked) - NAMED_ADDRESSES) > 0:
            named.append(f"{more} more")
        allowed = json.dumps([*self._allowed, *dict.fromkeys(map(_origin, blocked))])
        return f'blocked {", ".join(named)}. Or allow it in motion.json with "allow_network": {allowed}'
