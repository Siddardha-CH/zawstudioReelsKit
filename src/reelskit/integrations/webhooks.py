from __future__ import annotations

import hashlib
import hmac
import json
import socket
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, NamedTuple, override

from reelskit.loopback import LoopbackServer

SIGNATURE_HEADER = "X-Reels-Signature"
TOLERANCE_S = 300
MAX_BODY_BYTES = 64 * 1024
ALLOWED_TYPES = frozenset({"project.created", "render.started", "render.finished", "asset.updated"})
OUTSIDE_WINDOW = "the signature is outside the time window (possible replay)"


class WebhookError(ValueError):
    """Invalid webhook payload."""

    status = 400


class SignatureError(WebhookError):
    """Missing, stale or wrong webhook signature."""

    status = 401


class RepeatedError(WebhookError):
    """Valid webhook signature that was used before."""

    status = 409


class Signature(NamedTuple):
    timestamp: int
    mac: str


class UsedSignatures:
    """Accepted signatures, each kept until its own timestamp leaves the time window."""

    def __init__(self, tolerance: int = TOLERANCE_S) -> None:
        self._tolerance = tolerance
        self._timestamps: dict[str, int] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._timestamps)

    def claim(self, signature: Signature, now: int | None = None) -> None:
        """Check and remember in one step. The time window is checked again, because ``verify`` ran before the lock."""
        with self._lock:
            current = int(time.time()) if now is None else now
            oldest = current - self._tolerance
            self._timestamps = {mac: timestamp for mac, timestamp in self._timestamps.items() if timestamp >= oldest}
            if signature.timestamp < oldest:
                raise SignatureError(OUTSIDE_WINDOW)
            if signature.mac in self._timestamps:
                raise RepeatedError("this signature was already used; sign a new event with a new timestamp")
            self._timestamps[signature.mac] = signature.timestamp

    def release(self, signature: Signature) -> None:
        with self._lock:
            self._timestamps.pop(signature.mac, None)


def sign(secret: bytes, body: bytes, timestamp: int) -> str:
    """Return the signature header: HMAC-SHA256 over ``<timestamp>.<body>``."""
    mac = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def verify(secret: bytes, body: bytes, header: str, now: int | None = None, tolerance: int = TOLERANCE_S) -> Signature:
    """Check the time window and, in constant time, the signature. Only ``UsedSignatures`` recognises a repeated one."""
    parts = dict(item.split("=", 1) for item in header.split(",") if "=" in item)
    try:
        timestamp = int(parts["t"])
        received = parts["v1"]
    except KeyError, ValueError:
        raise SignatureError("missing or malformed signature header") from None
    current = int(time.time()) if now is None else now
    if abs(current - timestamp) > tolerance:
        raise SignatureError(OUTSIDE_WINDOW)
    expected = sign(secret, body, timestamp).split("v1=", 1)[1]
    if not hmac.compare_digest(expected.encode(), received.encode(errors="replace")):
        raise SignatureError("the signature does not match")
    return Signature(timestamp, expected)


def parse_event(body: bytes) -> dict[str, Any]:
    try:
        event = json.loads(body)
    except ValueError, RecursionError:
        raise WebhookError("the body is not valid JSON") from None
    if not isinstance(event, dict) or str(event.get("type")) not in ALLOWED_TYPES or "data" not in event:
        raise WebhookError("unknown event type or missing data field")
    return event


class WebhookHandler(BaseHTTPRequestHandler):
    secret: bytes = b""
    on_event: Callable[[dict[str, Any]], None] = staticmethod(lambda event: None)
    used: UsedSignatures = UsedSignatures()

    def do_POST(self) -> None:
        header = self.headers.get("Content-Length", "0")
        if not header.isdecimal():
            self._reply(400, "invalid Content-Length header")
            return
        length = int(header)
        if length > MAX_BODY_BYTES:
            self._reply(413, "the body is too large")
            return
        body = self.rfile.read(length)
        try:
            signature = verify(self.secret, body, self.headers.get(SIGNATURE_HEADER, ""))
            event = parse_event(body)
            self.used.claim(signature)
        except WebhookError as error:
            self._reply(error.status, str(error))
            return
        try:
            self.on_event(event)
        except Exception:
            self.used.release(signature)
            raise
        self._reply(202, "accepted")

    @override
    def log_message(self, format: str, *args: object) -> None:
        return

    def _reply(self, status: int, message: str) -> None:
        payload = json.dumps({"status": message}, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class LoopbackServerV6(LoopbackServer):
    address_family = socket.AF_INET6


def make_server(
    host: str,
    port: int,
    secret: bytes,
    on_event: Callable[[dict[str, Any]], None],
) -> ThreadingHTTPServer:
    if host not in LOOPBACK:
        raise ValueError(f"the receiver only binds to {', '.join(LOOPBACK)}; use a proxy for external access")
    handler = type(
        "BoundWebhookHandler",
        (WebhookHandler,),
        {"secret": secret, "on_event": staticmethod(on_event), "used": UsedSignatures()},
    )
    return LOOPBACK[host]((host, port), handler)


LOOPBACK = {"127.0.0.1": LoopbackServer, "localhost": LoopbackServer, "::1": LoopbackServerV6}
