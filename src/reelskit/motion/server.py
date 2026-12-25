from __future__ import annotations

import contextlib
import functools
import http.server
import os
import re
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO, cast, override

from reelskit.loopback import LoopbackServer

RUNTIME = Path(__file__).parent / "runtime"
RUNTIME_URL = "/@reelskit/"
MIME_TYPES = {".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml"}
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


class _Part:
    """The part of an open file that a range asks for. ``copyfile`` reads it to the end."""

    def __init__(self, file: BinaryIO, length: int) -> None:
        self._file, self._left = file, length

    def read(self, size: int = -1) -> bytes:
        size = self._left if size < 0 else min(size, self._left)
        data = self._file.read(size) if size > 0 else b""
        self._left -= len(data)
        return data

    def close(self) -> None:
        self._file.close()


class _Handler(http.server.SimpleHTTPRequestHandler):
    @override
    def translate_path(self, path: str) -> str:
        if path.startswith(RUNTIME_URL):
            return str(RUNTIME / Path(path.split("?")[0]).name)
        return super().translate_path(path)

    @override
    def guess_type(self, path: str | os.PathLike[str]) -> str:
        return MIME_TYPES.get(Path(path).suffix) or super().guess_type(path)

    @override
    def end_headers(self) -> None:
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    @override
    def send_head(self) -> BinaryIO | None:
        """Answer one byte range with 206, as browsers ask for parts of a video or a sound file to seek in them.

        Other range forms, such as several ranges at once, get the whole file, which HTTP allows.
        """
        match = _RANGE.fullmatch(self.headers.get("Range", "").strip())
        path = Path(self.translate_path(self.path))
        # A file asked for with a slash at the end gets the same 404 as without a range.
        folder_url = urllib.parse.urlsplit(self.path).path.endswith("/")
        if match is None or match.groups() == ("", "") or folder_url or not path.is_file():
            return super().send_head()
        size = path.stat().st_size
        first, last = match.groups()
        if first:
            start, end = int(first), min(int(last), size - 1) if last else size - 1
        else:
            start, end = max(0, size - int(last)), size - 1
        if start >= size or end < start:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        file = path.open("rb")
        try:
            file.seek(start)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
        except BaseException:
            file.close()  # the browser may close the connection before it gets the headers
            raise
        return cast("BinaryIO", _Part(file, end - start + 1))

    @override
    def log_message(self, format: str, *args: object) -> None:
        return


class _Server(LoopbackServer):
    daemon_threads = True
    request_queue_size = 256

    @override
    def finish_request(self, request: Any, client_address: Any) -> None:
        """Stay quiet when the browser leaves before the end of an answer, as it does when an error stops the film."""
        with contextlib.suppress(ConnectionError):
            super().finish_request(request, client_address)


@contextlib.contextmanager
def serve(root: Path) -> Iterator[str]:
    """Serve the repository on a random loopback port while the browsers render."""
    server = _Server(("127.0.0.1", 0), functools.partial(_Handler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
