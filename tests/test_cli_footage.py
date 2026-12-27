import contextlib
import io
import json
import shutil
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.recording import Recording
from reelskit.delivery.scenes import Scene
from reelskit.film.clips import Source
from reelskit.project import cut_list
from support import touch

PROJECT = Path("work/projects/film ż")
CUTS = {"talk.mp4": [2.0, 4.5], "short.mov": [], "locked.mp4": [1.0]}


def fake_recording(file: Path) -> Recording:
    if "broken" in file.name:
        raise ValueError(f"cannot read {file.name}, it is damaged, not fully copied or not a video")
    return Recording(Source(file, (720, 1280), 6.0, has_sound=True), (720, 1280), Fraction(30), 2)


def fake_cuts(recording: Recording, _: float = 0) -> list[float]:
    if "undecodable" in recording.file.name:
        raise ValueError("ffmpeg cannot read its pictures, Invalid data found")
    return CUTS[recording.file.name]


def fake_sheets(
    scenes: Sequence[Scene], recordings: Mapping[str, Recording], folder: Path, _: str
) -> dict[Path, tuple[Scene, ...]]:
    assert {scene.file for scene in scenes} == set(recordings)
    return {touch(folder / "sheet-01.png"): tuple(scenes)}


class FootageCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        (PROJECT / "data").mkdir(parents=True)
        self.which = self.enterContext(mock.patch.object(shutil, "which", return_value="ffmpeg"))
        self.replace("read_recording", fake_recording)
        self.replace("save_sheets", fake_sheets)
        self.replace("file_comment", lambda file: MARK if file.name.startswith("cut-") else "")
        self.cuts = self.replace("find_cuts", mock.Mock(side_effect=fake_cuts))
        self.other = self.replace("find_cuts_with_scenedetect", mock.Mock(return_value=[3.0]))
        self.talk = touch(PROJECT / "video" / "talk.mp4", b"recording")
        self.listed = PROJECT / "out" / "footage" / "scenes.json"

    def replace(self, name: str, stand_in: Any) -> Any:
        return self.enterContext(mock.patch(f"reelskit.cli.footage.{name}", stand_in))

    def run_footage(self, *options: str, code: int = 0) -> dict[str, Any]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["footage", str(PROJECT), *options, "--json"]), code, output.getvalue())
        answer: dict[str, Any] = json.loads(output.getvalue())
        return answer

    def message(self, *options: str) -> tuple[str, str]:
        """Return the code and the text of the only message of a run that fails."""
        (message,) = self.run_footage(*options, code=2)["messages"]
        return message["code"], message["text"]

    def test_scenes_of_all_recordings_are_numbered_and_saved(self) -> None:
        touch(PROJECT / "video" / "dzień 1" / "short.mov")
        answer = self.run_footage()
        sheet = str(self.listed.with_name("sheet-01.png"))
        self.assertEqual(answer["files"], [sheet, str(self.listed)])
        codes = [message["code"] for message in answer["messages"]]
        self.assertEqual(codes, ["footage.sheet_saved", "footage.scenes_saved", "footage.next_step"])
        first = {"number": 1, "file": "video/dzień 1/short.mov", "from": 0, "to": 6, "sheet": sheet}
        self.assertEqual(answer["data"]["scenes"][0], first)
        times = [(part["number"], part["from"], part["to"]) for part in answer["data"]["scenes"][1:]]
        self.assertEqual(times, [(2, 0, 2), (3, 2, 4.5), (4, 4.5, 6)])
        self.assertEqual(self.talk.read_bytes(), b"recording")

    def test_saved_list_is_a_valid_cut_list(self) -> None:
        self.run_footage()
        touch(cut_list.path_of(PROJECT), self.listed.read_bytes())
        parts = [(cut.file, cut.from_, cut.to, cut.speed, cut.note) for cut in cut_list.load(PROJECT)]
        self.assertEqual(parts[1], ("video/talk.mp4", 2, 4.5, 1, "scene 2"))
        self.assertEqual(len(parts), 3)

    def test_own_clips_of_the_kit_are_not_recordings(self) -> None:
        touch(PROJECT / "video" / "cut-01.mp4")
        self.assertEqual({part["file"] for part in self.run_footage()["data"]["scenes"]}, {"video/talk.mp4"})

    def test_unreadable_recordings_are_named_and_the_others_are_shown(self) -> None:
        touch(PROJECT / "video" / "broken.mp4")
        touch(PROJECT / "video" / "undecodable.mp4")
        answer = self.run_footage()
        left_out = [message for message in answer["messages"] if message["code"] == "footage.not_shown"]
        self.assertEqual([message["level"] for message in left_out], ["warn", "warn"])
        self.assertIn("video/broken.mp4 is left out of the contact sheet (cannot read", left_out[0]["text"])
        self.assertIn("video/undecodable.mp4 is left out of the contact sheet (ffmpeg", left_out[1]["text"])
        self.assertEqual([part["number"] for part in answer["data"]["scenes"]], [1, 2, 3])

    def test_project_without_recordings_says_where_they_belong(self) -> None:
        self.talk.unlink()
        code, text = self.message()
        self.assertEqual(code, "footage.no_recording")
        self.assertIn(f"in {PROJECT / 'video'}, copy your videos to this folder", text)
        self.assertFalse(self.listed.parent.exists())

    def test_missing_project_is_named(self) -> None:
        shutil.rmtree(PROJECT)
        self.assertRegex(self.message()[1], "^no such project: ")

    def test_missing_program_is_named(self) -> None:
        self.which.return_value = None
        self.assertRegex(self.message()[1], r"^ffmpeg and ffprobe not found in PATH, `reels footage` needs it$")

    def test_threshold_has_limits(self) -> None:
        self.run_footage()
        self.run_footage("--threshold", "6.5")
        self.assertEqual([call.args[1] for call in self.cuts.call_args_list], [10, 6.5])
        for value in ("0", "-3", "100.5", "nan"):
            self.assertEqual(self.message(f"--threshold={value}")[0], "footage.threshold", value)
        self.assertEqual(self.message("--threshold", "9", "--detector", "scenedetect")[0], "footage.threshold")

    def test_other_detector_is_used_on_request(self) -> None:
        scenes = self.run_footage("--detector", "scenedetect")["data"]["scenes"]
        self.assertEqual([(part["from"], part["to"]) for part in scenes], [(0, 3), (3, 6)])
        self.cuts.assert_not_called()
        self.other.side_effect = RuntimeError("missing package: scenedetect. Run: python -m pip install")
        self.assertRegex(self.message("--detector", "scenedetect")[1], "^missing package: scenedetect")


if __name__ == "__main__":
    unittest.main()
