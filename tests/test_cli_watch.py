import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.watching import ChangedError, Watcher
from reelskit.integrations.events import EventLog
from reelskit.project import workspace
from support import touch


class WatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.assertEqual(main(["init", "reel", "--projects-root", "."]), 0)
        self.output.seek(0)
        self.output.truncate()
        self.save(duration=4)
        self.sheets = mock.Mock()
        opened = contextlib.nullcontext(self.sheets)
        self.open = self.enterContext(mock.patch("reelskit.motion.render.open_sheets", return_value=opened))

    def save(self, **film: Any) -> None:
        touch(Path("reel/data/motion.json"), json.dumps({"page": "reel/film/index.html"} | film).encode())

    def watch(self, *changes: Callable[[], object], options: tuple[str, ...] = ()) -> None:
        """Make the changes one after another, each during a wait, and then press Ctrl+C."""
        steps = iter(changes)

        def wait(watcher: Watcher) -> None:
            step = next(steps, None)
            if step is None:
                raise KeyboardInterrupt
            step()
            watcher._known = watcher._look()

        with mock.patch.object(Watcher, "wait", wait):
            self.assertEqual(main(["watch", "reel", *options]), 130)

    def test_every_change_gets_a_check_and_a_sheet_from_one_browser(self) -> None:
        self.watch(lambda: self.save(duration=8))
        self.open.assert_called_once_with()
        self.assertEqual([call.args[0].duration for call in self.sheets.draw.call_args_list], [4, 8])
        self.assertEqual(self.output.getvalue().count("configuration and margins are valid"), 2)
        self.assertEqual(self.output.getvalue().count("Watching reel, Ctrl+C ends it."), 2)

    def test_mistake_is_printed_and_the_watch_goes_on(self) -> None:
        self.watch(lambda: self.save(duration="4"), lambda: self.save(duration=6))
        self.assertIn("[FAIL] motion.json: duration must be a number", self.errors.getvalue())
        self.assertEqual([call.args[0].duration for call in self.sheets.draw.call_args_list], [4, 6])

    def test_failed_sheet_is_printed_and_the_watch_goes_on(self) -> None:
        self.sheets.draw.side_effect = [RuntimeError("the film page did not start"), None]
        self.watch(lambda: self.save(duration=6))
        self.assertIn("[FAIL] the film page did not start", self.errors.getvalue())
        self.assertEqual(self.output.getvalue().count("saved a sheet of 24 frames"), 1)

    def test_sheet_that_a_newer_change_stops_is_not_reported(self) -> None:
        self.sheets.draw.side_effect = [ChangedError, None]
        self.watch(lambda: self.save(duration=6))
        self.assertEqual(self.output.getvalue().count("saved a sheet of 24 frames"), 1)
        self.assertEqual(self.errors.getvalue(), "[WARN] stopped by the user\n")

    def test_only_the_last_check_is_saved_in_the_event_log(self) -> None:
        self.watch(lambda: self.save(duration=6), lambda: self.save(duration="4"))
        self.assertEqual([record["event"] for record in EventLog(workspace.EVENTS).read()], ["check_failed"])

    def test_values_are_read_again_for_every_sheet(self) -> None:
        definition = {"price": {"type": "number", "default": 1}}
        self.save(duration=4, params=definition)
        values = touch(Path("values.json"), b'{"price": 2}')
        self.watch(lambda: touch(values, b'{"price": 3}'), options=("--params", "values.json"))
        self.assertEqual(
            [call.args[0].params for call in self.sheets.draw.call_args_list], [{"price": 2}, {"price": 3}]
        )

    def test_wrong_project_or_file_ends_the_command(self) -> None:
        for arguments, message in (
            (("missing",), "no motion.json or film.json"),
            (("reel", "--out", "sheet.jpg"), "--out must end with .png, not 'sheet.jpg'"),
        ):
            with self.subTest(message):
                self.assertEqual(main(["watch", *arguments]), 2)
                self.assertIn(message, self.errors.getvalue())
        self.sheets.draw.assert_not_called()
