import gc
import http.client
import json
import threading
import unittest
from unittest import mock

from reelskit.motion.network import ADDRESS_LENGTH, NAMED_ADDRESSES, NetworkGuard, address_problems

PAGE = "http://127.0.0.1:5000/film/index.html"
FONTS = "(download it to work/assets/fonts and run reels assets scan)"


class AddressTests(unittest.TestCase):
    def test_scheme_and_host_with_an_optional_port_are_accepted(self) -> None:
        good = ("https://example.com", "http://127.0.0.1:8080", "http://[::1]:65535", "HTTPS://Fonts.Example")
        self.assertEqual(address_problems(good), [])

    def test_everything_wider_or_unclear_is_refused_by_its_place_in_the_list(self) -> None:
        for address in (
            "https://*.example.com",
            "*",
            "https://example.com/",
            "https://example.com/fonts",
            "https://example.com?a=1",
            "https://name:word@example.com",
            "https://a.example;b.example",
            "https://example.com\n",
            "http://example.com:0",
            "http://example.com:65536",
            "http://[::::]",
            "wss://example.com",
            "file:///etc/hosts",
            "example.com",
            "",
        ):
            with self.subTest(address):
                self.assertEqual(
                    address_problems(["https://good.example", address]),
                    [
                        "motion.json: allow_network item 2 must be only a scheme and a host, "
                        f"such as https://example.com, not {address}"
                    ],
                )


class BrowserArgumentTests(unittest.TestCase):
    def arguments(self, *allowed: str) -> dict[str, str]:
        return dict(option.split("=", 1) for option in NetworkGuard(PAGE, allowed).browser_arguments)

    def test_only_the_film_goes_around_the_proxy(self) -> None:
        arguments = self.arguments()
        self.assertRegex(arguments["--proxy-server"], r"^http://127\.0\.0\.1:\d+$")
        self.assertEqual(arguments["--proxy-bypass-list"], "<-loopback>;127.0.0.1:5000")
        self.assertEqual(arguments["--host-resolver-rules"], "MAP * ~NOTFOUND, EXCLUDE 127.0.0.1")
        self.assertEqual(arguments["--force-webrtc-ip-handling-policy"], "disable_non_proxied_udp")

    def test_allowed_address_opens_one_host_and_port(self) -> None:
        arguments = self.arguments("https://Example.com", "http://example.com:8080", "http://[::1]:81")
        places = "127.0.0.1:5000;[::1]:81;example.com:443;example.com:8080"
        self.assertEqual(arguments["--proxy-bypass-list"], f"<-loopback>;{places}")
        rules = "MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE ::1, EXCLUDE example.com"
        self.assertEqual(arguments["--host-resolver-rules"], rules)


class ProblemTests(unittest.TestCase):
    def setUp(self) -> None:
        self.page = mock.Mock()

    def guard(self, *allowed: str) -> NetworkGuard:
        guard = NetworkGuard(PAGE, allowed)
        guard.watch(self.page)
        return guard

    def ask(self, address: str, kind: str) -> None:
        self.page.context.on.call_args.args[1](mock.Mock(url=address, resource_type=kind))

    def ask_proxy(self, guard: NetworkGuard, method: str, target: str) -> int:
        address = dict(option.split("=", 1) for option in guard.browser_arguments)["--proxy-server"]
        connection = http.client.HTTPConnection(address.removeprefix("http://"), timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, target)
        return connection.getresponse().status

    def test_film_and_allowed_addresses_are_no_problem(self) -> None:
        guard = self.guard("https://example.com")
        for address in (PAGE, "https://example.com/a.woff2", "wss://example.com/live", "blob:null/1", "data:,a"):
            self.ask(address, "fetch")
        self.assertEqual(guard.problem(), "")
        self.page.wait_for_timeout.assert_not_called()

    def test_every_kind_of_file_gets_its_own_fix(self) -> None:
        for kind, address, fix in (
            ("font", "https://fonts.example/a.woff2", FONTS),
            ("stylesheet", "https://fonts.example/css2?family=Inter", FONTS),
            ("stylesheet", "https://cdn.example/reset.css", "(save it next to the film page)"),
            ("script", "https://cdn.example/gsap.js", "(save it next to the film page)"),
            ("image", "https://cdn.example/a", "(download it to work/assets/photos and run reels assets scan)"),
            ("media", "https://cdn.example/a.mp3?v=1", "(download it to work/assets/music and run reels assets scan)"),
            ("media", "https://cdn.example/a.mp4", "(download it to work/assets/video and run reels assets scan)"),
            ("document", "https://cdn.example/", "(remove it from the page)"),
        ):
            with self.subTest(kind=kind, address=address):
                guard = self.guard()
                self.ask(address, kind)
                self.assertTrue(guard.problem().startswith(f"blocked {address} {fix}. Or allow it"), guard.problem())

    def test_message_holds_the_entry_that_allows_the_address(self) -> None:
        guard = self.guard("https://example.com")
        self.ask("https://name:word@fonts.example/a.woff2", "font")
        self.page.on.call_args.args[1](mock.Mock(url="ws://127.0.0.1:81/live"))
        end = '"allow_network": ["https://example.com", "https://fonts.example", "http://127.0.0.1:81"]'
        self.assertIn(end, guard.problem())
        self.assertEqual(address_problems(json.loads(guard.problem().partition('"allow_network": ')[2])), [])

    def test_many_and_long_addresses_stay_readable(self) -> None:
        guard = self.guard()
        for number in range(NAMED_ADDRESSES + 2):
            self.ask(f"https://fonts.example/{number}{'a' * 500}", "font")
        self.ask("https://fonts.example/0" + "a" * 500, "font")
        text = guard.problem()
        self.assertEqual((text.count(FONTS), text.count("https://fonts.example/")), (1, NAMED_ADDRESSES))
        self.assertIn(f"{FONTS}, 2 more. Or allow it", text)
        self.assertLess(len(text), NAMED_ADDRESSES * ADDRESS_LENGTH + 300)

    def test_proxy_refuses_every_method_and_names_what_the_page_did_not_report(self) -> None:
        for method, target, address in (
            ("GET", "http://127.0.0.1:81/a", "http://127.0.0.1:81/a"),
            ("POST", "http://example.com/a", "http://example.com/a"),
            ("CONNECT", "example.com:443", "https://example.com"),
            ("CONNECT", "example.com:80", "http://example.com"),
            ("CONNECT", "[::1]:8443", "https://[::1]:8443"),
        ):
            with self.subTest(method=method, target=target):
                guard = self.guard()
                self.assertEqual(self.ask_proxy(guard, method, target), 403)
                self.assertTrue(guard.problem().startswith(f"blocked {address} (remove it"), guard.problem())

    def test_address_seen_twice_is_named_once_with_its_file(self) -> None:
        guard = self.guard()
        self.ask_proxy(guard, "CONNECT", "fonts.example:443")
        self.page.wait_for_timeout.side_effect = lambda _: self.ask("https://fonts.example/a.woff2", "font")
        self.assertTrue(guard.problem().startswith(f"blocked https://fonts.example/a.woff2 {FONTS}. Or"))

    def test_closed_browser_does_not_hide_the_address(self) -> None:
        guard = self.guard()
        self.ask_proxy(guard, "GET", "http://example.com/a")
        self.page.wait_for_timeout.side_effect = Exception("Target closed")
        self.assertIn("http://example.com/a", guard.problem())


class ProxyLifeTests(unittest.TestCase):
    def test_proxy_ends_with_its_guard(self) -> None:
        before = set(threading.enumerate())
        guard = NetworkGuard(PAGE, ())
        (thread,) = set(threading.enumerate()) - before
        del guard
        gc.collect()
        thread.join(10)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
