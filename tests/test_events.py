import tempfile
import unittest
from codecs import BOM_UTF8
from datetime import datetime
from pathlib import Path

from reelskit.integrations.events import Event, EventLog


class EventTests(unittest.TestCase):
    def test_unknown_event_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Event("unknown", "demo")

    def test_personal_data_keys_are_rejected(self) -> None:
        for key in ("user_email", "client_ip", "home_address", "phone"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Event("render_started", "demo", {key: "x"})

    def test_ip_is_matched_only_as_a_word(self) -> None:
        event = Event("render_started", "demo", {"clip": 1, "script": "a", "description": "b"})
        self.assertEqual(len(event.properties), 3)

    def test_naive_time_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Event("render_started", "demo", occurred_at=datetime(2026, 1, 1))

    def test_log_round_trip(self) -> None:
        log = EventLog(Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.jsonl")
        self.assertEqual(log.read(), [])
        log.append(Event("render_started", "demo", {"provider": "ffmpeg"}))
        record = log.read()[0]
        self.assertEqual((record["event"], record["properties"]), ("render_started", {"provider": "ffmpeg"}))

    def test_name_with_half_of_an_emoji_is_kept(self) -> None:
        log = EventLog(Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.jsonl")
        log.append(Event("webhook_received", "żółty film \ud83c"))
        checked = log.read_checked()
        self.assertEqual([record["project"] for record in checked.records], ["żółty film \ud83c"])
        self.assertEqual(checked.damaged_lines, [])
        self.assertIn("żółty", log.path.read_text(encoding="utf-8"))

    def test_damaged_lines_are_skipped_and_numbered(self) -> None:
        log = EventLog(Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.jsonl")
        log.append(Event("render_started", "one"))
        with log.path.open("ab") as handle:
            handle.write(b'{"event": "ren\n[1, 2]\n\xff\xfe\n')
        log.append(Event("render_finished", "two"))
        checked = log.read_checked()
        self.assertEqual([record["project"] for record in checked.records], ["one", "two"])
        self.assertEqual(checked.damaged_lines, [2, 3, 4])

    def test_a_bom_does_not_hide_the_first_event(self) -> None:
        log = EventLog(Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.jsonl")
        log.append(Event("render_started", "one"))
        log.path.write_bytes(BOM_UTF8 + log.path.read_bytes())
        log.append(Event("render_finished", "two"))
        checked = log.read_checked()
        self.assertEqual([record["project"] for record in checked.records], ["one", "two"])
        self.assertEqual(checked.damaged_lines, [])

    def test_next_event_starts_on_a_new_line_after_an_unfinished_one(self) -> None:
        log = EventLog(Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.jsonl")
        log.path.write_text('{"event": "ren', encoding="utf-8")
        log.append(Event("render_started", "demo"))
        checked = log.read_checked()
        self.assertEqual([record["project"] for record in checked.records], ["demo"])
        self.assertEqual(checked.damaged_lines, [1])
        self.assertTrue(log.path.read_text(encoding="utf-8").endswith("\n"))


if __name__ == "__main__":
    unittest.main()
