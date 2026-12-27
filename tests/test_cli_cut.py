import contextlib
import io
import json
import shutil
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import versions
from reelskit.cli.app import main
from reelskit.delivery import cut_freshness, cut_sources
from reelskit.delivery.cut_clip import MARK, CutClip
from reelskit.delivery.profiles import Quality
from reelskit.delivery.recording import Recording
from reelskit.film.clips import Source
from support import touch

PROJECT = Path("work/projects/film ż")
REEL = {"slug": "reel", "format": "9:16", "fps": 30, "resolution": "720p", "duration_s": 4, "elements": []}
SRT = b"1\n00:00:01,000 --> 00:00:02,000\nOne\n\n2\n00:00:03,000 --> 00:00:05,000\nTwo\n"


def fake_recording(file: Path) -> Recording:
    """Read a recording of 6 seconds without ffprobe. The name decides what is wrong with it."""
    if "broken" in file.name:
        raise ValueError(f"cannot read {file.name}, it is damaged, not fully copied or not a video")
    size = (1920, 1080) if "wide" in file.name else (720, 1280)
    transfer = "smpte2084" if "hdr" in file.name else None
    return Recording(Source(file, size, 6.0, has_sound=True, transfer=transfer), size, Fraction(30), 2)


def fake_save(clip: CutClip, quality: Quality, out: Path, made_from: str) -> None:
    touch(out, f"{quality.name} {clip.frames}".encode())
    touch(Path("made_from.txt"), made_from.encode())


def fake_tags(file: Path) -> dict[str, str]:
    return {"comment": MARK, "description": Path("made_from.txt").read_text()}


class CutCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.object(shutil, "which", return_value="ffmpeg"))
        self.enterContext(mock.patch.object(cut_sources, "read_recording", fake_recording))
        self.enterContext(mock.patch("reelskit.film.clips._missing_filters", return_value=["zscale"]))
        self.enterContext(mock.patch("reelskit.cli.cut.save", fake_save))
        self.comment = self.enterContext(mock.patch("reelskit.cli.cut.file_comment", return_value=MARK))
        self.talk = touch(PROJECT / "video" / "talk.mp4", b"recording")
        self.clip = PROJECT / "video" / "cut-01.mp4"
        self.captions = PROJECT / "data" / "captions.json"
        self.write(self.part(0.5, 2), self.part(4, 6, note="koniec"))

    def part(self, start: float, end: float, file: str = "video/talk.mp4", **fields: Any) -> dict[str, Any]:
        return {"file": file, "from": start, "to": end} | fields

    def write(self, *parts: dict[str, Any]) -> None:
        touch(PROJECT / "data" / "cuts.json", json.dumps({"cuts": parts}).encode())

    def run_cut(self, *options: str, code: int = 0) -> dict[str, Any]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["cut", str(PROJECT), *options, "--json"]), code, output.getvalue())
        answer: dict[str, Any] = json.loads(output.getvalue())
        return answer

    def codes(self, command: str) -> list[str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main([command, str(PROJECT), "--json"])
        return [message["code"] for message in json.loads(output.getvalue())["messages"]]

    def messages(self, *options: str, code: int = 0) -> list[tuple[str, str]]:
        return [(item["code"], item["text"]) for item in self.run_cut(*options, code=code)["messages"]]

    def test_clip_with_captions_of_the_recording(self) -> None:
        touch(self.talk.with_suffix(".srt"), SRT)
        answer = self.run_cut()
        self.assertEqual(self.clip.read_bytes(), b"standard 105")
        clip = {"file": str(self.clip), "seconds": 3.5, "width": 720, "height": 1280, "fps": 30, "sound": True}
        self.assertEqual(answer["data"]["clip"], clip)
        last = self.part(4, 6, note="koniec") | {"speed": 1, "clip_from": 1.5, "clip_to": 3.5}
        self.assertEqual(answer["data"]["cuts"][1], last)
        self.assertEqual(answer["data"]["captions"], {"file": str(self.captions), "count": 2})
        self.assertEqual(answer["files"], [str(self.clip), str(self.captions)])
        codes = [message["code"] for message in answer["messages"]]
        self.assertEqual(codes, ["cuts.saved", "cuts.captions_text", "cuts.captions_moved"])
        saved = json.loads(self.captions.read_bytes())["captions"]
        self.assertEqual([(item["start"], item["end"]) for item in saved], [(0.5, 1.5), (1.5, 2.5)])

    def test_second_cut_keeps_captions_that_were_changed(self) -> None:
        touch(self.talk.with_suffix(".srt"), SRT)
        self.run_cut()
        self.assertEqual(self.messages()[-1][0], "cuts.captions_moved")
        own = touch(self.captions, b'{"captions": []}')
        self.assertIn("cuts.captions_copy", [code for code, _ in self.messages()])
        self.assertEqual(self.captions.with_name("captions.backup-1.json").read_bytes(), b'{"captions": []}')
        self.assertNotEqual(own.read_bytes(), b'{"captions": []}')

    def test_captions_without_a_recording_are_not_touched(self) -> None:
        touch(self.captions, b"mine")
        code, text = self.messages()[-1]
        self.assertEqual(code, "cuts.captions_kept")
        self.assertIn(f"copy it to {self.talk.with_name('talk.captions.json')} and cut again", text)
        self.assertEqual(self.captions.read_bytes(), b"mine")

    def test_other_name_gets_its_own_captions(self) -> None:
        touch(self.captions, b"mine")
        self.assertEqual(
            [code for code, _ in self.messages("--out", "short.mp4", "--quality", "draft")], ["cuts.saved"]
        )
        self.assertEqual(Path("short.mp4").read_bytes(), b"draft 105")
        touch(self.talk.with_suffix(".srt"), SRT)
        self.run_cut("--out", "short.mp4")
        self.assertTrue(Path("short.captions.json").is_file())
        self.assertEqual(self.captions.read_bytes(), b"mine")

    def test_every_problem_of_the_list_is_named_and_nothing_is_saved(self) -> None:
        for name in ("broken", "hdr"):
            touch(PROJECT / "video" / f"{name}.mp4")
        self.write(
            self.part(0, 1, "video/lost.mp4"),
            self.part(0, 6.05),
            self.part(0, 6.03),
            self.part(0, 1, "video/broken.mp4"),
            self.part(0, 1, "video/hdr.mp4"),
        )
        found = self.messages(code=2)
        codes = ["cuts.no_recording", "clip.unreadable", "clip.hdr", "cuts.too_long"]
        self.assertEqual([code for code, _ in found], codes)
        self.assertEqual(found[-1][1], "cuts.json: cuts item 2: to is 6.05 s, but video/talk.mp4 ends at 6.000 s")
        self.assertFalse(self.clip.exists())

    def test_zoom_is_remembered_and_belongs_to_every_cut(self) -> None:
        self.assertEqual(self.messages("--zoom-cuts")[1][0], "cuts.zoom")
        self.assertTrue(Path("made_from.txt").read_text().endswith(" with zoom"))
        self.assertNotIn("cuts.zoom", [code for code, _ in self.messages()])
        self.assertNotIn("zoom", Path("made_from.txt").read_text())

    def test_old_clip_is_named_until_the_next_cut(self) -> None:
        self.run_cut()
        self.enterContext(mock.patch.object(cut_freshness, "file_tags", fake_tags))
        self.enterContext(mock.patch.object(versions, "run_engine", side_effect=RuntimeError("no render in this test")))
        page = touch(PROJECT / "page.html").as_posix()
        touch(PROJECT / "data" / "motion.json", json.dumps({"page": page, "duration": 4}).encode())
        touch(PROJECT / "data" / "reel.json", json.dumps(REEL).encode())
        for parts, expected in (((0.5, 2), (4, 6)), []), (((0.5, 2), (4, 5.5)), ["cuts.older_clip"]):
            self.write(*(self.part(*part) for part in parts))
            for command in ("check", "render", "credits"):
                with self.subTest(command, parts=parts):
                    self.assertEqual([code for code in self.codes(command) if code.startswith("cuts.")], expected)

    def test_recording_and_other_videos_are_never_replaced(self) -> None:
        advice = "Choose another --out, or another recording in the list"
        for name, out in (("video/talk.mp4", self.talk), ("video/cut-01.mp4", touch(self.clip, b"holiday"))):
            self.write(self.part(0, 1, name))
            text = f"cuts.json names {out}, the file that this command saves. {advice}"
            self.assertEqual(self.messages("--out", str(out), code=2), [("cuts.own_clip", text)])
        self.write(self.part(0, 1))
        self.comment.return_value = ""
        touch(self.clip, b"holiday")
        self.assertEqual(self.messages(code=2)[0][0], "cuts.other_file")
        self.assertEqual((self.talk.read_bytes(), self.clip.read_bytes()), (b"recording", b"holiday"))

    def test_other_shapes_get_a_warning(self) -> None:
        touch(PROJECT / "video" / "wide.mp4")
        self.write(self.part(0, 1), self.part(0, 1, "video/wide.mp4"))
        self.assertEqual([code for code, _ in self.messages()], ["cuts.shapes", "cuts.saved"])

    def test_missing_parts_of_the_command(self) -> None:
        self.assertEqual(self.messages("--out", "clip.mov", code=2)[0][1], "--out must end with .mp4, not 'clip.mov'")
        with mock.patch.object(shutil, "which", return_value=None):
            self.assertEqual(self.messages(code=2)[0][0], "program.missing")
        (PROJECT / "data" / "cuts.json").unlink()
        self.assertEqual(self.messages(code=2)[0][0], "cuts.missing")
        shutil.rmtree(PROJECT / "data")
        self.assertEqual(self.messages(code=2)[0][0], "project.missing")

    def test_table_shows_the_place_of_every_part(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            main(["cut", str(PROJECT)])
        self.assertIn(
            "2     video/talk.mp4  0:04.000  0:06.000  1      0:01.500 to 0:03.500  koniec", output.getvalue()
        )

    def test_check_names_problems_of_the_list_and_of_its_recordings(self) -> None:
        reel = {"slug": "film", "format": "9:16", "fps": 30, "resolution": "1080p", "duration_s": 4, "elements": []}
        touch(PROJECT / "data" / "reel.json", json.dumps(reel).encode())
        self.assertEqual(self.check(), (0, ["film.missing", "project.valid"]))
        self.write(self.part(0, 9), self.part(0, 1, "video/lost.mp4"))
        self.assertEqual(self.check(), (0, ["cuts.no_recording", "cuts.too_long", "film.missing", "project.valid"]))
        with mock.patch.object(shutil, "which", return_value=None):
            self.assertIn("clip.not_checked", self.check()[1])
        self.write(self.part(2, 1))
        self.assertEqual(self.check(), (1, ["cuts.wrong_value"]))

    def check(self) -> tuple[int, list[str]]:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = main(["check", str(PROJECT), "--json"])
        return code, [message["code"] for message in json.loads(output.getvalue())["messages"]]


if __name__ == "__main__":
    unittest.main()
