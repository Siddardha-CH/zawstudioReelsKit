import contextlib
import io
import json
import shutil
import tempfile
import unittest
from collections.abc import Sequence
from fractions import Fraction
from math import inf
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery import cut_freshness, cut_sources
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.cut_freshness import list_mark
from reelskit.delivery.recording import Recording
from reelskit.film.clips import Source
from reelskit.project import cut_list
from reelskit.sound import pauses
from reelskit.sound.levels import Levels
from support import touch

PROJECT = Path("work/projects/film ż")
LIST = PROJECT / "data" / "cuts.json"
VOICE = [-5.0] * 100
SPEECH = (*VOICE, *[-60.0] * 200, *VOICE, *[-60.0] * 50, *VOICE, *[-60.0] * 100)


def fake_recording(file: Path) -> Recording:
    """Read a recording of 6.5 seconds without ffprobe. The name tells if it has sound."""
    return Recording(Source(file, (720, 1280), 6.5), (720, 1280), Fraction(30), "mute" not in file.name)


def fake_measure(file: Path, duration: float) -> Levels:
    peaks = (-inf,) * 650 if "silent" in file.name else SPEECH
    return Levels(peaks, peaks)


class PausesCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.object(shutil, "which", return_value="ffmpeg"))
        for place in (cut_sources, "reelskit.cli.pauses"):
            name = place if isinstance(place, str) else place.__name__
            self.enterContext(mock.patch(f"{name}.read_recording", fake_recording))
        self.enterContext(mock.patch.object(pauses, "measure", fake_measure))
        self.enterContext(mock.patch("reelskit.cli.pauses.file_comment", self.comment))
        (PROJECT / "data").mkdir(parents=True)
        self.talk = touch(PROJECT / "video" / "talk ż.mp4", b"recording")

    def comment(self, file: Path) -> str:
        return MARK if file.name == "cut-01.mp4" else ""

    def run_cut(self, *options: str, code: int = 0) -> dict[str, Any]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            found = main(["cut", str(PROJECT), "--remove-silence", *options, "--json"])
        self.assertEqual(found, code, output.getvalue())
        answer: dict[str, Any] = json.loads(output.getvalue())
        return answer

    def codes(self, *options: str, code: int = 0) -> list[str]:
        return [message["code"] for message in self.run_cut(*options, code=code)["messages"]]

    def failure(self, *options: str) -> tuple[str, str]:
        (message,) = self.run_cut(*options, code=2)["messages"]
        return message["code"], message["text"]

    def write(self, *parts: dict[str, Any]) -> bytes:
        return touch(LIST, json.dumps({"cuts": parts}).encode()).read_bytes()

    def times(self) -> Sequence[tuple[str, float, float]]:
        return [(part["file"], part["from"], part["to"]) for part in json.loads(LIST.read_bytes())["cuts"]]

    def test_only_recording_becomes_a_list_without_pauses(self) -> None:
        touch(PROJECT / "video" / "cut-01.mp4")
        touch(PROJECT / "video" / "notes.txt")
        answer = self.run_cut()
        name = "video/talk ż.mp4"
        self.assertEqual(self.times(), [(name, 0, 1.2), (name, 2.8, 5.7)])
        self.assertEqual([message["code"] for message in answer["messages"]], ["cuts.pauses_removed", "cuts.next"])
        self.assertEqual(answer["messages"][0]["text"], f"6.5 s -> 4.1 s, 2 cuts saved: {LIST}")
        self.assertEqual(answer["files"], [str(LIST)])
        facts = {"file": name, "cuts": 2, "removed": 2.4, "limit_db": -40, "quietest_db": -60}
        self.assertEqual(answer["data"]["silence"], {"before": 6.5, "after": 4.1, "cuts": 2, "recordings": [facts]})
        self.assertEqual(len(answer["data"]["cuts"]), 2)
        self.assertEqual(self.talk.read_bytes(), b"recording")

    def test_second_run_changes_nothing_and_a_file_starts_again(self) -> None:
        self.run_cut()
        before = LIST.read_bytes()
        self.assertEqual(self.codes(), ["cuts.no_pauses"])
        self.assertEqual(LIST.read_bytes(), before)
        answer = self.run_cut("--file", str(self.talk), "--margin", "0.1", "--min-pause", "0.4")
        self.assertEqual([time[1:] for time in self.times()], [(0, 1.1), (2.9, 4.1), (4.4, 5.6)])
        codes = [message["code"] for message in answer["messages"]]
        self.assertEqual(codes, ["cuts.list_copy", "cuts.pauses_removed", "cuts.next"])
        self.assertEqual(LIST.with_name("cuts.backup-1.json").read_bytes(), before)

    def test_clip_is_old_as_soon_as_the_list_is_written(self) -> None:
        self.write({"file": "video/talk ż.mp4", "from": 0, "to": 6.5})
        touch(PROJECT / "video" / "cut-01.mp4")
        tags = {"comment": MARK, "description": list_mark(cut_list.load(PROJECT), zoom=True)}
        self.enterContext(mock.patch.object(cut_freshness, "file_tags", return_value=tags))
        self.assertEqual(cut_freshness.notes(PROJECT), [])
        self.run_cut()
        text = f'cut-01.mp4 was made from an older cuts.json: run `reels cut "{PROJECT.as_posix()}" --zoom-cuts`'
        self.assertEqual(cut_freshness.notes(PROJECT), [text])

    def test_smaller_margin_shortens_the_same_cuts(self) -> None:
        self.run_cut()
        text = self.run_cut("--margin", "0.1")["messages"][1]["text"]
        self.assertEqual(text, f"4.1 s -> 3.8 s, 2 cuts saved: {LIST}")
        self.assertEqual([time[1:] for time in self.times()], [(0, 1.1), (2.9, 5.6)])

    def test_list_of_the_person_keeps_its_order_speed_and_notes(self) -> None:
        touch(PROJECT / "video" / "mute.mp4")
        broll = {"file": "video/mute.mp4", "from": 0, "to": 5}
        talk = {"file": "video/talk ż.mp4", "from": 0.5, "to": 4, "speed": 2, "note": "start"}
        self.write(broll, talk)
        self.assertEqual(self.codes(), ["cuts.no_sound", "cuts.list_copy", "cuts.pauses_removed", "cuts.next"])
        expected = [broll, talk | {"to": 1.2}, talk | {"from": 2.8}]
        self.assertEqual(json.loads(LIST.read_bytes())["cuts"], expected)

    def test_own_limit_replaces_the_measured_one(self) -> None:
        self.assertEqual(self.codes("--threshold", "-70"), ["cuts.no_pauses"])
        self.assertFalse(LIST.exists())
        message = "every part of the list is quiet, so nothing would stay. Choose a lower --threshold"
        self.assertEqual(self.failure("--threshold", "-1"), ("cuts.all_quiet", message))
        self.assertFalse(LIST.exists())

    def test_recording_without_any_sound_stays(self) -> None:
        for name in ("mute.mp4", "silent.mp4"):
            touch(PROJECT / "video" / name)
            self.assertEqual(self.codes("--file", f"video/{name}"), ["cuts.no_sound", "cuts.no_pauses"])

    def test_recording_is_named_when_it_is_not_clear(self) -> None:
        touch(PROJECT / "video" / "b.MOV")
        message = f"name a recording with --file, {PROJECT / 'video'} has b.MOV and talk ż.mp4"
        self.assertEqual(self.failure(), ("cuts.which_recording", message))
        shared = touch(Path("work/assets/video/shop.mp4"))
        self.run_cut("--file", str(shared.absolute()))
        self.assertEqual(self.times()[0][0], "work/assets/video/shop.mp4")
        touch(PROJECT / "video" / "cut-01.mp4")
        self.assertEqual(self.failure("--file", "video/cut-01.mp4")[0], "cuts.which_recording")
        self.assertEqual(self.failure("--file", "lost.mp4")[0], "cuts.no_recording")
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.failure("--file", str(touch(Path(folder, "a.mp4"))))[0], "cuts.which_recording")

    def test_project_without_recordings(self) -> None:
        shutil.rmtree(PROJECT / "video")
        message = f"there is no recording in {PROJECT / 'video'}, put one there or name it with --file"
        self.assertEqual(self.failure(), ("cuts.no_recording", message))
        with mock.patch.object(shutil, "which", return_value=None):
            self.assertEqual(self.failure()[0], "program.missing")

    def test_options_that_do_not_fit(self) -> None:
        text = "--margin 0.3 is too long for pauses of 0.6 s: lower it or raise --min-pause"
        self.assertEqual(self.failure("--margin", "0.3"), ("cuts.options", text))
        text = "--min-pause must be more than two margins, so more than {} s, not {}"
        self.assertEqual(self.failure("--min-pause", "0.3"), ("cuts.options", text.format("0.4", "0.3")))
        both = ("--margin", "0.3", "--min-pause", "0.6")
        self.assertEqual(self.failure(*both), ("cuts.options", text.format("0.6", "0.6")))
        text = "--remove-silence only writes the cut list, use --out and --zoom-cuts in the next run"
        self.assertEqual(self.failure("--out", "a.mp4", "--zoom-cuts"), ("cuts.options", text))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["cut", str(PROJECT), "--margin", "0", "--file", "a.mp4", "--json"]), 2)
        self.assertIn("--file and --margin can only be used with --remove-silence", output.getvalue())

    def test_number_outside_its_limits(self) -> None:
        for option, value in (("--threshold", "0"), ("--threshold", "-35dB"), ("--margin", "nan")):
            errors = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(errors):
                main(["cut", str(PROJECT), "--remove-silence", option, value])
            self.assertIn(f"argument {option}: must be a number of", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
