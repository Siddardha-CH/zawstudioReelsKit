import contextlib
import io
import json
import shutil
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery import scene_grades
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.recording import Recording
from reelskit.delivery.scene_grades import GradedScene
from reelskit.delivery.scene_measures import Measures
from reelskit.delivery.scenes import Scene
from reelskit.film.clips import Source
from reelskit.project import cut_list
from reelskit.sound.bands import Bands
from support import touch

PROJECT = Path("work/projects/film ż")
CLEAR = Measures(dark=8, bright=75.456, edge=4.5, shake=0.2, sound=Bands(speech=-20, noise=-55, low=-60, deep=-80))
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
    scenes: Sequence[GradedScene], recordings: Mapping[str, Recording], folder: Path, _: str
) -> dict[Path, tuple[GradedScene, ...]]:
    assert {graded.scene.file for graded in scenes} == set(recordings)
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
        self.measures: dict[int, Measures | None] = {}
        self.enterContext(mock.patch.object(scene_grades, "measure_scene", self.measure))
        self.talk = touch(PROJECT / "video" / "talk.mp4", b"recording")
        self.listed = PROJECT / "out" / "footage" / "scenes.json"

    def replace(self, name: str, stand_in: Any) -> Any:
        return self.enterContext(mock.patch(f"reelskit.cli.footage.{name}", stand_in))

    def measure(self, _: Recording, scene: Scene) -> Measures | None:
        return self.measures.get(scene.number, CLEAR)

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
        self.assertEqual(codes, ["footage.sheet_saved", "footage.scenes_saved", "footage.grades", "footage.next_step"])
        first = {"number": 1, "file": "video/dzień 1/short.mov", "from": 0, "to": 6, "sheet": sheet}
        light = {"dark_percent": 8, "bright_percent": 75.46, "edge_px": 4.5, "shake_percent": 0.2}
        measured = light | {"speech_db": -20, "noise_db": -55, "low_tones_db": -60, "deep_tones_db": -80}
        self.assertEqual(answer["data"]["scenes"][0], first | {"grade": "good", "reasons": [], "measured": measured})
        times = [(part["number"], part["from"], part["to"]) for part in answer["data"]["scenes"][1:]]
        self.assertEqual(times, [(2, 0, 2), (3, 2, 4.5), (4, 4.5, 6)])
        self.assertEqual(self.talk.read_bytes(), b"recording")

    def test_best_scenes_come_first_and_the_list_keeps_the_order_of_the_recordings(self) -> None:
        self.measures = {1: replace(CLEAR, edge=11, sound=None), 2: replace(CLEAR, bright=25)}
        scenes = self.run_footage()["data"]["scenes"]
        self.assertEqual([(part["number"], part["grade"]) for part in scenes], [(3, "good"), (2, "fair"), (1, "poor")])
        self.assertEqual(scenes[2]["reasons"], ["out of focus (edges 11.0 pixels wide)"])
        self.assertEqual((scenes[2]["measured"]["edge_px"], scenes[2]["measured"]["speech_db"]), (11, None))
        cuts = json.loads(self.listed.read_text(encoding="utf-8"))["cuts"]
        notes = ["scene 1, poor: out of focus", "scene 2, fair: dark", "scene 3, good"]
        self.assertEqual([cut["note"] for cut in cuts], notes)
        self.assertEqual([cut["from"] for cut in cuts], [0, 2, 4.5])

    def test_scene_without_a_grade_is_named_and_kept(self) -> None:
        self.measures = {1: None, 3: None}
        answer = self.run_footage()
        warning = answer["messages"][0]
        self.assertEqual((warning["level"], warning["code"]), ("warn", "footage.not_graded"))
        self.assertEqual(warning["text"], "no grade for scene 1, 3, ffmpeg cannot read the pictures")
        last = answer["data"]["scenes"][-1]
        self.assertEqual((last["number"], last["grade"], last["measured"]), (3, "not graded", None))

    def test_table_shows_the_number_behind_a_grade(self) -> None:
        self.measures = {1: replace(CLEAR, shake=2.25), 2: replace(CLEAR, bright=25)}
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["footage", str(PROJECT)]), 0)
        rows = [" ".join(line.split()) for line in output.getvalue().splitlines()]
        poor = "1 poor video/talk.mp4 0:00.000 shaky (moves by 2.2 % of the picture)"
        fair = "2 fair video/talk.mp4 0:02.000 dark (bright parts at 25 %)"
        first = rows.index("3 good video/talk.mp4 0:04.500")
        self.assertEqual(rows[first + 1 : first + 3], [fair, poor])

    def test_saved_list_is_a_valid_cut_list(self) -> None:
        self.run_footage()
        touch(cut_list.path_of(PROJECT), self.listed.read_bytes())
        parts = [(cut.file, cut.from_, cut.to, cut.speed, cut.note) for cut in cut_list.load(PROJECT)]
        self.assertEqual(parts[1], ("video/talk.mp4", 2, 4.5, 1, "scene 2, good"))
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
