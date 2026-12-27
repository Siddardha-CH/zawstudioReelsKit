from __future__ import annotations

import contextlib
import http.server
import os
import threading
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any, override

from reelskit.loopback import LoopbackServer
from reelskit.motion.access import Access, Refused, film_access
from reelskit.motion.spec import MotionSpec

MIME_TYPES = {".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml"}


class _Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, access: Access, **options: Any) -> None:
        self._access = access
        super().__init__(*args, **options)

    @override
    def parse_request(self) -> bool:
        """Check the file before any other step, so that the file which was checked is the one that is sent."""
        if not super().parse_request():
            return False
        try:
            self._file = self._access.find(self.path)
        except Refused as reason:
            self.send_error(HTTPStatus.FORBIDDEN, str(reason))
        except FileNotFoundError:
            self.send_error(HTTPStatus.NOT_FOUND)
        else:
            return True
        return False

    @override
    def translate_path(self, path: str) -> str:
        return str(self._file)

    @override
    def guess_type(self, path: str | os.PathLike[str]) -> str:
        return MIME_TYPES.get(Path(path).suffix) or super().guess_type(path)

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


class FilmServer:
    """Serves the files of one film at a time on a random loopback port. Another film keeps the same address."""

    def __init__(self, root: Path, spec: MotionSpec) -> None:
        self.show(root, spec)
        self._server = _Server(("127.0.0.1", 0), self._answer)
        self.address = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _answer(self, *request: Any) -> _Handler:
        return _Handler(*request, access=self._access)

    def show(self, root: Path, spec: MotionSpec) -> None:
        self._access = film_access(root, spec.page, spec.allow_folders)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@contextlib.contextmanager
def serve(root: Path, spec: MotionSpec) -> Iterator[str]:
    """Serve the files of one film while the browsers render."""
    server = FilmServer(root, spec)
    try:
        yield server.address
    finally:
        server.close()
