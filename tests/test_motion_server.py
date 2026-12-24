import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from reelskit.motion.server import serve
from support import touch


class ServerTests(unittest.TestCase):
    def test_project_files_and_runtime_are_served(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(root / "page.html", b"film")
        base = self.enterContext(serve(root))
        with urlopen(f"{base}/page.html") as page:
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

    def test_server_starts_without_asking_dns_for_its_name(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(socket, "getfqdn", side_effect=AssertionError("the server asked DNS")), serve(root) as base:
            self.assertTrue(base.startswith("http://127.0.0.1:"))


if __name__ == "__main__":
    unittest.main()
