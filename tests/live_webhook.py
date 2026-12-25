import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from collections.abc import Iterator
from contextlib import contextmanager

from live_support import LiveTestCase
from reelskit.integrations.webhooks import SIGNATURE_HEADER, sign


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return int(server.getsockname()[1])


class WebhookProcessTests(LiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.secret = secrets.token_hex(16)
        self.port = free_port()

    @contextmanager
    def receiver(self) -> Iterator[None]:
        environment = os.environ | {"REELS_WEBHOOK_TOKEN": self.secret}
        command = [sys.executable, "-m", "reelskit", "webhook", "serve", "--port", str(self.port)]
        process = subprocess.Popen(command, cwd=self.root, env=environment, stdout=subprocess.DEVNULL)
        try:
            self.wait(process)
            yield
        finally:
            process.terminate()
            process.wait(timeout=10)

    def wait(self, process: subprocess.Popen[bytes]) -> None:
        for _ in range(100):
            if process.poll() is not None:
                self.fail("the receiver stopped during the start")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.1)
        self.fail("the receiver did not start in time")

    def post(self, body: bytes, signature: str) -> int:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("POST", "/", body, {SIGNATURE_HEADER: signature})
            return connection.getresponse().status
        finally:
            connection.close()

    def test_signed_event_is_logged_once_and_a_wrong_signature_is_refused(self) -> None:
        body, cut_emoji = (
            json.dumps({"type": "render.finished", "data": {"project": name}}).encode()
            for name in ("live", "film \ud83c")
        )
        now = int(time.time())
        with self.receiver():
            self.assertEqual(self.post(body, sign(self.secret.encode(), body, now)), 202)
            self.assertEqual(self.post(body, sign(self.secret.encode(), body, now)), 409)
            self.assertEqual(self.post(cut_emoji, sign(self.secret.encode(), cut_emoji, now)), 202)
            self.assertEqual(self.post(body, sign(b"other", body, now)), 401)
            self.assertEqual(self.post(body, sign(self.secret.encode(), body, now - 3600)), 401)
            self.assertEqual(self.post(body, f"t={now},v1=é"), 401)
        events = self.reels("events")
        self.assertEqual(events.count("webhook_received"), 2)

    def test_incomplete_request_is_closed_while_others_are_answered(self) -> None:
        body = json.dumps({"type": "render.started", "data": {"project": "live"}}).encode()
        with self.receiver(), socket.create_connection(("127.0.0.1", self.port), timeout=10) as incomplete:
            incomplete.sendall(b"POST / HTTP/1.1\r\nContent-Length: 100\r\n\r\nabc")
            self.assertEqual(self.post(body, sign(self.secret.encode(), body, int(time.time()))), 202)
            with incomplete.makefile("rb") as stream:
                self.assertIn(b" 408 ", stream.read())
        self.assertEqual(self.reels("events").count("webhook_received"), 1)


if __name__ == "__main__":
    unittest.main()
