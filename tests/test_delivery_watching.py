import tempfile
from collections.abc import Callable
from pathlib import Path
from unittest import TestCase, mock

from reelskit.delivery import watching
from reelskit.delivery.freshness import inputs
from reelskit.delivery.watching import LIST_S, POLL_S, SETTLE_S, ChangedError, Watcher
from reelskit.project.workspace import THEME
from support import touch


class Clock:
    """Clock that runs only while the watcher sleeps, and saves files at chosen moments."""

    def __init__(self) -> None:
        self.now = 0.0
        self.plan: list[tuple[float, Callable[[], object]]] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        due = [save for moment, save in self.plan if moment <= self.now]
        self.plan = [(moment, save) for moment, save in self.plan if moment > self.now]
        for save in due:
            save()


class WatcherTests(TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.root / "projects/reel"
        self.page = touch(self.project / "film/index.html")
        self.clock = Clock()
        self.enterContext(mock.patch.object(watching, "time", self.clock))

    def save(self, name: str, content: bytes) -> Callable[[], object]:
        return lambda: touch(self.root / name, content)

    def watcher(self) -> Watcher:
        return Watcher(self.project, self.root, [self.root / "values.json"], [self.project / "film/sheet.png"])

    def test_files_that_are_saved_together_count_once(self) -> None:
        watcher = self.watcher()
        last = 1 + SETTLE_S - POLL_S
        self.clock.plan = [
            (1, self.save("projects/reel/film/index.html", b"new")),
            (last, self.save("projects/reel/film/film.js", b"new")),
        ]
        watcher.wait()
        self.assertEqual(self.clock.now, last + SETTLE_S)
        watcher.require_unchanged()

    def test_change_during_a_run_stops_it_and_starts_the_next_one(self) -> None:
        watcher = self.watcher()
        watcher.require_unchanged()
        touch(self.page, b"new")
        self.assertRaises(ChangedError, watcher.require_unchanged)
        watcher.wait()
        self.assertEqual(self.clock.now, SETTLE_S)
        watcher.require_unchanged()

    def test_results_and_hidden_files_do_not_count(self) -> None:
        watcher = self.watcher()
        for name in ("out/frames.png", ".cache/clips/1.jpg", "film/.film.js.swp", "film/sheet.png"):
            with self.subTest(name):
                touch(self.project / name)
                watcher.require_unchanged()

    def test_code_is_read_again_only_after_a_change(self) -> None:
        watcher = self.watcher()
        with mock.patch.object(watching, "inputs", wraps=inputs) as listed:
            for _ in range(3):
                watcher.require_unchanged()
            listed.assert_not_called()
            self.clock.plan = [(1, self.save("projects/reel/film/index.html", b"new"))]
            watcher.wait()
            listed.assert_called_once()

    def test_new_file_in_an_empty_folder_counts(self) -> None:
        (self.project / "data/captions").mkdir(parents=True)
        watcher = self.watcher()
        touch(self.project / "data/captions/en.srt")
        self.assertRaises(ChangedError, watcher.require_unchanged)

    def test_file_that_new_code_names_is_followed(self) -> None:
        shared = touch(self.root / "shared/logo.png")
        watcher = self.watcher()
        self.clock.plan = [(1, self.save("projects/reel/film/index.html", b'<img src="shared/logo.png">'))]
        watcher.wait()
        touch(shared, b"new logo")
        self.assertRaises(ChangedError, watcher.require_unchanged)

    def test_missing_file_outside_the_project_is_noticed_later(self) -> None:
        touch(self.page, b'<img src="shared/logo.png">')
        watcher = self.watcher()
        self.clock.plan = [(1, self.save("shared/logo.png", b"logo"))]
        watcher.wait()
        self.assertEqual(self.clock.now, LIST_S + SETTLE_S)

    def test_theme_extra_and_deleted_files_count(self) -> None:
        for name, change in (
            (THEME, lambda: touch(self.root / THEME, b"{}")),
            ("values.json", lambda: touch(self.root / "values.json", b"{}")),
            ("deleted", self.page.unlink),
        ):
            watcher = self.watcher()
            with self.subTest(name):
                change()
                self.assertRaises(ChangedError, watcher.require_unchanged)
