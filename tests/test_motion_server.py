import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from reelskit.motion.access import HIDDEN, LINKED, OUTSIDE
from reelskit.motion.render import _page_url
from reelskit.motion.server import serve
from reelskit.motion.spec import MotionSpec
from support import link, touch

PROJECT = "work/projects/demo"
SECRET = b"client list"


def film(root: Path) -> MotionSpec:
    """Make a project with a page."""
    touch(root / PROJECT / "data/motion.json")
    touch(root / PROJECT / "index.html", b"film")
    return MotionSpec(f"{PROJECT}/index.html", 1)


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.spec = film(self.root)

    def test_project_files_and_runtime_are_served(self) -> None:
        base = self.enterContext(serve(self.root, self.spec))
        with urlopen(f"{base}/{self.spec.page}") as page:
            self.assertEqual(page.read(), b"film")
        with urlopen(f"{base}/@reelskit/motion.js") as script:
            self.assertEqual(script.headers["Content-Type"], "text/javascript")

    def test_part_of_a_file_is_served_for_a_range(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = bytes(range(256)) * 4
        touch(root / "clip.mp4", data[:1000])
        base = self.enterContext(serve(root))
        cases = {
            "bytes=10-19": (10, 19),
            "bytes=990-": (990, 999),
            "bytes=-10": (990, 999),
            "bytes=995-5000": (995, 999),
            "bytes=-5000": (0, 999),
        }
        for header, (start, end) in cases.items():
            with self.subTest(range=header), urlopen(Request(f"{base}/clip.mp4", headers={"Range": header})) as part:
                self.assertEqual(part.status, 206)
                self.assertEqual(part.read(), data[start : end + 1])
                self.assertEqual(part.headers["Content-Range"], f"bytes {start}-{end}/1000")
                self.assertEqual(part.headers["Content-Type"], "video/mp4")
        with urlopen(f"{base}/clip.mp4") as whole:
            self.assertEqual((whole.status, len(whole.read())), (200, 1000))
            self.assertEqual(whole.headers["Accept-Ranges"], "bytes")

    def test_range_outside_the_file_is_refused(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(root / "clip.mp4", b"x" * 1000)
        base = self.enterContext(serve(root))
        for header in ("bytes=1000-", "bytes=20-10", "bytes=-0"):
            with self.subTest(range=header), self.assertRaises(HTTPError) as caught:
                urlopen(Request(f"{base}/clip.mp4", headers={"Range": header}))
            self.assertEqual(caught.exception.code, 416)
            self.assertEqual(caught.exception.headers["Content-Range"], "bytes */1000")
            caught.exception.close()

    def test_file_with_a_slash_at_the_end_is_missing_with_or_without_a_range(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(root / "clip.mp4", b"x" * 1000)
        base = self.enterContext(serve(root))
        for headers in ({}, {"Range": "bytes=10-19"}):
            with self.subTest(headers=headers), self.assertRaises(HTTPError) as caught:
                urlopen(Request(f"{base}/clip.mp4/", headers=headers))
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()

    def test_page_opens_from_a_folder_with_any_name(self) -> None:
        base = self.enterContext(serve(self.root, self.spec))
        for folder in ("C# film", "50%20off", "50% off", "żółty+biały", "a;b&c=d"):
            page = f"{PROJECT}/{folder}/index.html"
            touch(self.root / page, folder.encode())
            with self.subTest(folder), urlopen(_page_url(base, MotionSpec(page, 1))) as answer:
                self.assertEqual(answer.read().decode(), folder)
        self.assertEqual(_page_url("http://a", MotionSpec("why?/a.html", 1)), "http://a/why%3F/a.html")

    def test_server_starts_without_asking_dns_for_its_name(self) -> None:
        dns = patch.object(socket, "getfqdn", side_effect=AssertionError("the server asked DNS"))
        with dns, serve(self.root, self.spec) as base:
            self.assertTrue(base.startswith("http://127.0.0.1:"))

    def test_browser_that_leaves_early_is_not_reported_as_an_error(self) -> None:
        page = _page_url(self.enterContext(serve(self.root, self.spec)), self.spec)
        for error, reported in ((ConnectionAbortedError, False), (ValueError, True)):
            failing = patch("http.server.SimpleHTTPRequestHandler.do_GET", side_effect=error)
            with self.subTest(error=error.__name__), failing, patch("sys.stderr") as output:
                self.assertRaises(ConnectionError, urlopen, page, timeout=10)
                self.assertEqual(output.write.called, reported)


class ClosedFileTests(unittest.TestCase):
    """Sends the bytes of a request without a client, because a browser cleans a path before it sends it."""

    address: tuple[str, int]

    @classmethod
    def setUpClass(cls) -> None:
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for name in ("work/projects/other film/private.txt", ".env", f"{PROJECT}/.env", "notes.txt"):
            touch(root / name, SECRET)
        link(root / PROJECT / "away", root / "work/projects/other film")
        host, port = cls.enterClassContext(serve(root, film(root))).removeprefix("http://").split(":")
        cls.address = (host, int(port))

    def ask(self, target: str, method: str = "GET") -> bytes:
        with socket.create_connection(self.address, timeout=10) as connection:
            connection.sendall(f"{method} {target} HTTP/1.0\r\n\r\n".encode())
            return b"".join(iter(lambda: connection.recv(65536), b""))

    def assert_closed(self, *targets: str, statuses: tuple[int, ...] = (403,)) -> None:
        for target in targets:
            with self.subTest(target):
                answer = self.ask(target)
                self.assertIn(int(answer.split()[1]), statuses)
                self.assertNotIn(SECRET, answer)

    def test_files_outside_the_project_are_refused(self) -> None:
        self.assert_closed(
            "/work/projects/other%20film/private.txt",
            "/work/projects/other%20film/none.txt",
            "/WORK/PROJECTS/OTHER%20FILM/PRIVATE.TXT",
            "/work/projects/OTHERF~1/private.txt",
            "/work/./projects//other%20film/private.txt",
            "/notes.txt",
            "/notes.txt?x=/@reelskit/motion.js",
            "/notes.txt#/@reelskit/motion.js",
            "notes.txt",
            "/.env",
        )

    def test_way_up_is_refused_in_every_spelling(self) -> None:
        for up in ("..", "%2e%2e", ".%2E", "%2e."):
            self.assert_closed(
                f"/work/projects/demo/{up}/other%20film/private.txt",
                f"/work/projects/demo%2f{up}%2fother%20film%2fprivate.txt",
                f"/work/projects/demo/{up}/index.html",
                f"/@reelskit/{up}/server.py",
                f"/{up}/{up}/{up}/{up}/etc/passwd",
            )

    def test_spelling_that_only_some_systems_understand_never_opens_a_file(self) -> None:
        self.assert_closed(
            "/work/projects/demo/%252e%252e/other%20film/private.txt",
            "/work/projects/demo/%25252e%25252e/other%20film/private.txt",
            "/work/projects/demo/..\\other%20film\\private.txt",
            "/work/projects/demo/..%5cother%20film%5cprivate.txt",
            "/work/projects/demo/..%255cother%20film%255cprivate.txt",
            "/work/projects/demo/C:%5cWindows%5cwin.ini",
            "/work/projects/demo/.env::$DATA",
            "/work/projects/demo/.env.",
            "/work/projects/demo/.env%20",
            "/work/projects/demo/ENV~1",
            "/work/projects/other%20film::$INDEX_ALLOCATION/private.txt",
            "/work/projects/other%20film./private.txt",
            "/work/projects/demo/%c0%ae%c0%ae/other%20film/private.txt",
            "/@reelskit/C:server.py",
            statuses=(403, 404),
        )

    def test_drives_and_network_folders_are_refused(self) -> None:
        self.assert_closed("/C:/Windows/win.ini", "/C%3a%5cWindows%5cwin.ini", "//localhost/c$/Windows/win.ini")
        self.assert_closed("/%5c%5clocalhost%5cc$%5cWindows%5cwin.ini", "/%5c%5c%3f%5cC:%5cWindows%5cwin.ini")

    def test_zero_byte_and_broken_text_are_refused(self) -> None:
        self.assert_closed(f"/{PROJECT}/index.html%00", f"/{PROJECT}/%00", "/notes.txt%00.js", "/%ff%fe")

    def test_folders_are_never_listed(self) -> None:
        for folder in ("/", "/work/", "/work/projects", "/work/projects/", "/work/projects/other%20film/", "/%2e/"):
            with self.subTest(folder):
                answer = self.ask(folder)
                self.assertTrue(answer.startswith(b"HTTP/1.0 403 "), answer)
                self.assertNotIn(b"private", answer)
        for folder in ("/work/projects/demo", "/work/projects/demo/", "/work/projects/demo/data/", "/@reelskit/"):
            with self.subTest(folder):
                answer = self.ask(folder)
                self.assertTrue(answer.startswith(b"HTTP/1.0 404 "), answer)
                self.assertNotIn(b"motion.js", answer)

    def test_links_that_lead_outside_are_refused(self) -> None:
        self.assert_closed("/work/projects/demo/away/private.txt", "/work/projects/demo/away/none.txt")
        self.assert_reason("/work/projects/demo/away/private.txt", LINKED)

    def test_every_method_checks_the_file(self) -> None:
        for method in ("HEAD", "POST", "PUT"):
            with self.subTest(method):
                self.assertTrue(self.ask("/notes.txt", method).startswith(b"HTTP/1.0 403 "))

    def test_reason_is_in_the_status_line(self) -> None:
        self.assert_reason("/notes.txt", OUTSIDE)
        self.assert_reason("/work/projects/demo/.env", HIDDEN)

    def assert_reason(self, target: str, reason: str) -> None:
        self.assertEqual(self.ask(target).split(b"\r\n")[0].decode(), f"HTTP/1.0 403 {reason}")


if __name__ == "__main__":
    unittest.main()
