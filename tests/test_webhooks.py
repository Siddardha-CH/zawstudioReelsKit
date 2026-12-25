import json
import socket
import threading
import time
import unittest
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
from typing import Any
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from reelskit.integrations.webhooks import (
    LOOPBACK,
    SIGNATURE_HEADER,
    TOLERANCE_S,
    RepeatedError,
    Signature,
    SignatureError,
    UsedSignatures,
    WebhookError,
    make_server,
    parse_event,
    sign,
    verify,
)

SECRET = b"test-secret-0123456789"
BODY = b'{"type": "render.finished", "data": {"project": "demo"}}'
NOW = 1_800_000_000
POLL_S = 0.01


def has_ipv6() -> bool:
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
    except OSError:
        return False
    return True


class SignatureTests(unittest.TestCase):
    def test_signed_body_is_accepted(self) -> None:
        verify(SECRET, BODY, sign(SECRET, BODY, NOW), now=NOW)

    def test_wrong_secret_is_rejected(self) -> None:
        with self.assertRaisesRegex(WebhookError, "does not match"):
            verify(b"other-secret-0123456789", BODY, sign(SECRET, BODY, NOW), now=NOW)

    def test_malformed_signatures_are_rejected(self) -> None:
        headers = ("", "x", "t=,v1=", f"t={NOW}", "v1=ab", f"t={NOW},v1=", f"t={NOW},v1=é", f"t={NOW},v1=\udcff")
        for header in (*headers, "t=now,v1=ab", f"t={'9' * 5000},v1=ab"):
            with self.subTest(header=header[:30]), self.assertRaises(SignatureError):
                verify(SECRET, BODY, header, now=NOW)

    def test_unreadable_bodies_are_rejected(self) -> None:
        for body in (b"", b"\xff", b"[]", b'{"type": ["render.finished"], "data": 1}', b"[" * 60_000):
            with self.subTest(body=body[:30]), self.assertRaises(WebhookError):
                parse_event(body)

    def test_stale_timestamp_is_rejected(self) -> None:
        with self.assertRaisesRegex(WebhookError, "possible replay"):
            verify(SECRET, BODY, sign(SECRET, BODY, NOW), now=NOW + TOLERANCE_S + 1)

    def test_header_order_and_extra_parts_do_not_change_the_signature(self) -> None:
        header = sign(SECRET, BODY, NOW)
        timestamp, mac = header.split(",")
        for variant in (header, f"{mac},{timestamp}", f"{header},v0=x", f"{timestamp.replace('=', '= ')},{mac}"):
            with self.subTest(header=variant):
                self.assertEqual(verify(SECRET, BODY, variant, now=NOW), Signature(NOW, mac.removeprefix("v1=")))

    def test_unknown_event_type_is_rejected(self) -> None:
        with self.assertRaises(WebhookError):
            parse_event(b'{"type": "evil", "data": {}}')


class UsedSignatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.used = UsedSignatures()

    def test_signature_is_refused_until_its_own_timestamp_expires(self) -> None:
        early = Signature(NOW + TOLERANCE_S, "early")
        self.used.claim(early, now=NOW)
        for now in (NOW, NOW + TOLERANCE_S + 1, NOW + 2 * TOLERANCE_S):
            with self.subTest(now=now - NOW), self.assertRaises(RepeatedError):
                self.used.claim(early, now=now)
        with self.assertRaisesRegex(SignatureError, "time window"):
            self.used.claim(early, now=NOW + 2 * TOLERANCE_S + 1)
        self.assertEqual(len(self.used), 0)

    def test_old_signatures_are_forgotten(self) -> None:
        for age in range(3):
            self.used.claim(Signature(NOW + age, f"mac-{age}"), now=NOW + age)
        self.assertEqual(len(self.used), 3)
        self.used.claim(Signature(NOW + TOLERANCE_S + 2, "new"), now=NOW + TOLERANCE_S + 2)
        self.assertEqual(len(self.used), 2)

    def test_released_signature_can_be_claimed_again(self) -> None:
        signature = Signature(NOW, "mac")
        self.used.claim(signature, now=NOW)
        self.used.release(signature)
        self.used.claim(signature, now=NOW)

    def test_only_one_of_many_threads_gets_the_signature(self) -> None:
        start = threading.Barrier(16)

        def claim() -> bool:
            start.wait(timeout=10)
            try:
                self.used.claim(Signature(NOW, "mac"), now=NOW)
            except RepeatedError:
                return False
            return True

        with ThreadPoolExecutor(16) as pool:
            results = [pool.submit(claim) for _ in range(16)]
        self.assertEqual(sum(result.result() for result in results), 1)


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.received: list[dict[str, Any]] = []
        server = self.enterContext(make_server("127.0.0.1", 0, SECRET, self.received.append))
        threading.Thread(target=server.serve_forever, args=[POLL_S], daemon=True).start()
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"

    def post(self, body: bytes, signature: str) -> int:
        try:
            with urlopen(Request(self.url, data=body, headers={SIGNATURE_HEADER: signature})) as response:
                return int(response.status)
        except HTTPError as error:
            error.close()
            return error.code

    @contextmanager
    def serving(self, on_event: Callable[[dict[str, Any]], None]) -> Iterator[mock.Mock]:
        """Send ``post`` to another server with this callback and yield the mock that gets its errors."""
        with (
            make_server("127.0.0.1", 0, SECRET, on_event) as server,
            mock.patch.object(server, "handle_error") as errors,
        ):
            threading.Thread(target=server.serve_forever, args=[POLL_S], daemon=True).start()
            self.url = f"http://127.0.0.1:{server.server_address[1]}"
            yield errors
            server.shutdown()

    def test_valid_event_reaches_the_callback(self) -> None:
        self.assertEqual(self.post(BODY, sign(SECRET, BODY, int(time.time()))), 202)
        self.assertEqual(self.received, [json.loads(BODY)])

    def test_errors_use_the_right_http_status(self) -> None:
        self.assertEqual(self.post(BODY, ""), 401)
        self.assertEqual(self.post(b"{", sign(SECRET, b"{", int(time.time()))), 400)
        self.assertEqual(self.received, [])

    def test_repeated_signature_gets_409_and_no_new_event(self) -> None:
        now = int(time.time())
        header = sign(SECRET, BODY, now)
        self.assertEqual(self.post(BODY, header), 202)
        for repeated in (header, header, ",".join(reversed(header.split(","))), f"{header},v0=x"):
            with self.subTest(header=repeated):
                self.assertEqual(self.post(BODY, repeated), 409)
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.post(BODY, sign(SECRET, BODY, now + 1)), 202)
        self.assertEqual(len(self.received), 2)

    def test_refused_requests_are_not_remembered(self) -> None:
        now = int(time.time())
        with mock.patch.object(UsedSignatures, "claim") as claim:
            self.assertEqual(self.post(BODY, f"t={now},v1=ab"), 401)
            self.assertEqual(self.post(BODY, sign(SECRET, BODY, now - TOLERANCE_S - 60)), 401)
            self.assertEqual(self.post(b"{", sign(SECRET, b"{", now)), 400)
        claim.assert_not_called()

    def test_repeat_is_refused_while_the_first_request_still_runs(self) -> None:
        started, finish = threading.Event(), threading.Event()

        def slow(event: dict[str, Any]) -> None:
            started.set()
            finish.wait(timeout=10)

        header = sign(SECRET, BODY, int(time.time()))
        with self.serving(slow), ThreadPoolExecutor(1) as pool:
            first = pool.submit(self.post, BODY, header)
            self.assertTrue(started.wait(timeout=10))
            self.assertEqual(self.post(BODY, header), 409)
            finish.set()
            self.assertEqual(first.result(timeout=10), 202)

    def test_failed_event_can_be_sent_again(self) -> None:
        header = sign(SECRET, BODY, int(time.time()))
        with self.serving(mock.Mock(side_effect=[OSError("disk full"), None])) as errors:
            with self.assertRaises(ConnectionError):
                self.post(BODY, header)
            errors.assert_called_once()
            self.assertEqual([self.post(BODY, header) for _ in range(2)], [202, 409])

    def test_non_ascii_signature_gets_a_reply(self) -> None:
        self.assertEqual(self.post(BODY, f"t={int(time.time())},v1=é"), 401)

    def test_public_bind_is_refused(self) -> None:
        for host in ("0.0.0.0", "::", "192.168.0.10", "example.com", ""):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, "only binds to"):
                make_server(host, 0, SECRET, self.received.append)

    def test_every_allowed_host_answers(self) -> None:
        for host in LOOPBACK:
            if host == "::1" and not has_ipv6():
                continue
            with self.subTest(host=host), make_server(host, 0, SECRET, self.received.append) as server:
                threading.Thread(target=server.serve_forever, args=[POLL_S], daemon=True).start()
                connection = HTTPConnection(str(server.server_address[0]), server.server_address[1], timeout=10)
                connection.request("POST", "/", BODY, {SIGNATURE_HEADER: sign(SECRET, BODY, int(time.time()))})
                self.assertEqual(connection.getresponse().status, 202)
                connection.close()
                server.shutdown()


if __name__ == "__main__":
    unittest.main()
