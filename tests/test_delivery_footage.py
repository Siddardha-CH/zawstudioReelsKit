import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from live_support import DASH_LIST
from reelskit.delivery.footage import Footage, find_videos, measure_motion, scan
from reelskit.delivery.loop_preview import MARK
from reelskit.delivery.profiles import VERTICAL
from support import link, touch


def timeline(fps: int, changes: list[float]) -> list[tuple[float, float]]:
    return [(index / fps, change) for index, change in enumerate(changes)]


class MotionTests(unittest.TestCase):
    def measure(self, changes: list[float]) -> int | None:
        rate = measure_motion(timeline(60, changes))
        return None if rate is None else round(rate)

    def test_real_and_repeated_frames_are_told_apart(self) -> None:
        self.assertEqual(self.measure([4.0] * 60), 60)
        self.assertEqual(self.measure([0.1, 4.0] * 30), 30)
        self.assertEqual(self.measure([0.0, 4.0, 0.0, 0.0, 4.0] * 12), 24)

    def test_slow_parts_and_pauses_do_not_lower_the_rate(self) -> None:
        self.assertAlmostEqual(self.measure([9.0] * 30 + [0.5] * 30) or 0, 60, delta=2)
        self.assertEqual(self.measure([4.0] * 20 + [0.0] * 60 + [4.0] * 20), 60)

    def test_still_picture_has_no_rate(self) -> None:
        self.assertIsNone(self.measure([0.0] * 60))


class FolderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "video"

    def names(self) -> list[str]:
        return [path.relative_to(self.folder).as_posix() for path in find_videos(self.folder)]

    def test_videos_of_all_folders_are_found_in_the_order_of_their_names(self) -> None:
        for name in ("b.mp4", "dzień 2/a.MOV", "a.mkv", "notes.txt", "clips.mp4/one.mp4", "._b.mp4", "dzień 2/.c.mov"):
            touch(self.folder / name)
        self.assertEqual(self.names(), ["a.mkv", "b.mp4", "clips.mp4/one.mp4", "dzień 2/a.MOV"])

    def test_hidden_folders_are_left_out(self) -> None:
        for name in (".cache/proxy.mp4", "day/.Trashes/501/old.mp4", "day/take.mp4", "clips.old/b.mp4"):
            touch(self.folder / name)
        link(self.folder / ".day", self.folder / "day")
        self.assertEqual(self.names(), ["clips.old/b.mp4", "day/take.mp4"])

    def test_project_in_a_hidden_folder_has_its_videos(self) -> None:
        self.folder = self.folder / ".work" / "video"
        touch(self.folder / "take.mp4")
        self.assertEqual(self.names(), ["take.mp4"])

    def test_missing_folder_has_no_videos(self) -> None:
        self.assertEqual(self.names(), [])

    def test_links_in_a_circle_are_read_once(self) -> None:
        touch(self.folder / "one" / "take.mp4")
        touch(self.folder / "two" / "take.mp4")
        link(self.folder / "one" / "other", self.folder / "two")
        link(self.folder / "two" / "other", self.folder / "one")
        self.assertEqual(self.names(), ["one/other/take.mp4", "one/take.mp4"])

    def test_linked_disk_with_recordings_is_read(self) -> None:
        touch(self.folder.with_name("disk") / "take.mp4")
        link(self.folder / "disk", self.folder.with_name("disk"))
        self.assertEqual(self.names(), ["disk/take.mp4"])


def answer(**changes: Any) -> str:
    stream = {"width": 1920, "height": 1080, "avg_frame_rate": "60/1"} | changes
    return json.dumps({"streams": [stream], "format": {"duration": "4.0"}})


class SkippedClipTests(unittest.TestCase):
    """Answers of ffmpeg and ffprobe are replaced, so every kind of damage is tested without them."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "video"
        self.probed: dict[str, tuple[int, str, str]] = {}
        self.decoded: dict[str, tuple[int, str, str]] = {}
        self.which = self.enterContext(mock.patch("shutil.which", return_value="tool"))
        self.enterContext(mock.patch("subprocess.run", side_effect=self.run_tool))

    def run_tool(self, command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        if command[0] == "ffprobe":
            result = self.probed.get(Path(command[-1]).name, (0, answer(), ""))
        else:
            result = self.decoded.get(Path(command[command.index("-i") + 1]).name, (0, "", ""))
        return subprocess.CompletedProcess(command, *result)

    def reason(self, footage: Footage, name: str = "bad.mp4") -> str:
        self.assertEqual([clip.name for clip in footage.clips], ["good.mp4"])
        self.assertEqual(len(footage.skipped), 1)
        start = f"video/{name} is left out of the recommendation: "
        self.assertTrue(footage.skipped[0].startswith(start), footage.skipped[0])
        self.assertEqual(footage.warnings, footage.skipped)
        return footage.skipped[0].removeprefix(start)

    def test_preview_of_a_loop_is_not_footage(self) -> None:
        touch(self.folder / "take.loop.mp4", MARK.encode())
        self.assertEqual(scan(self.folder), Footage())
        touch(self.folder / "own.loop.mp4")
        self.assertEqual([clip.name for clip in scan(self.folder).clips], ["own.loop.mp4"])

    def test_unusable_file_is_named_and_the_good_one_is_kept(self) -> None:
        touch(self.folder / "good.mp4")
        touch(self.folder / "bad.mp4")
        for outcome, reason in (
            ((1, "{}", "[mov] moov atom not found"), "it is damaged, not fully copied or not a video"),
            ((0, '{"streams": [], "format": {"duration": "2.0"}}', ""), "it has no video stream"),
            ((0, '{"streams": [{}]}', ""), "the file does not state its picture size and frame rate and duration"),
            ((0, '{"streams": [{"width": 9, "height": 9, "avg_frame_rate": "9/1"}]}', ""), "not state its duration"),
            ((0, answer(avg_frame_rate="0/0"), ""), "the file does not state its frame rate"),
            ((0, answer(width=0, height=0), ""), "the file does not state its picture size"),
            ((0, answer(avg_frame_rate="fast"), ""), "ffprobe gives an answer that cannot be read"),
            ((0, answer(side_data_list=[{"rotation": None}]), ""), "ffprobe gives an answer that cannot be read"),
            ((0, "", ""), "ffprobe gives an answer that cannot be read"),
            ((0, "[]", ""), "ffprobe gives an answer that cannot be read"),
        ):
            with self.subTest(outcome=outcome):
                self.probed["bad.mp4"] = outcome
                self.assertTrue(self.reason(scan(self.folder)).endswith(reason))

    def test_clip_with_a_good_header_and_damaged_pictures_is_left_out(self) -> None:
        touch(self.folder / "good.mp4")
        touch(self.folder / "bad.mp4")
        for outcome, reason in (
            ((69, "", "Error"), "ffmpeg cannot decode it"),
            ((0, "", "[matroska] File ended prematurely"), "its middle cannot be read"),
            ((0, "frame:0 pts:NOPTS pts_time:NOPTS\nlavfi.signalstats.YDIF=4.0\n", ""), "its frames have no time"),
        ):
            with self.subTest(outcome=outcome):
                self.decoded["bad.mp4"] = outcome
                self.assertTrue(self.reason(scan(self.folder)).startswith(reason))

    def test_empty_file_is_left_out(self) -> None:
        touch(self.folder / "good.mp4")
        touch(self.folder / "takes" / "bad.mp4", b"")
        self.assertEqual(self.reason(scan(self.folder), "takes/bad.mp4"), "the file is empty")

    def test_locked_file_is_left_out(self) -> None:
        touch(self.folder / "good.mp4")
        touch(self.folder / "bad.mp4")
        open_file = Path.open

        def locked(path: Path, *arguments: Any, **options: Any) -> Any:
            if path.name == "bad.mp4":
                raise PermissionError(13, "Permission denied")
            return open_file(path, *arguments, **options)

        with mock.patch.object(Path, "open", autospec=True, side_effect=locked):
            footage = scan(self.folder)
        self.assertEqual(self.reason(footage), "it cannot be opened: Permission denied")

    def test_folder_without_a_usable_clip_says_that_footage_is_ignored(self) -> None:
        touch(self.folder / "bad.mp4", b"")
        touch(self.folder / "worse.mp4", b"")
        footage = scan(self.folder)
        self.assertEqual((footage.clips, len(footage.skipped)), ((), 2))
        self.assertEqual(footage.warnings[:-1], footage.skipped)
        self.assertIn("the same as without footage", footage.warnings[-1])

    def test_linked_folders_are_read_once_even_in_a_circle(self) -> None:
        touch(self.folder / "good.mp4")
        touch(self.folder.parent / "disk" / "far.mp4")
        for name, target in (("disk", self.folder.parent / "disk"), ("a", self.folder), ("b", self.folder)):
            link(self.folder / name, target)
        self.assertEqual([clip.name for clip in scan(self.folder).clips], ["far.mp4", "good.mp4"])

    def test_video_shorter_than_its_sound_is_still_used(self) -> None:
        touch(self.folder / "good.mp4")
        self.decoded["good.mp4"] = (0, "", "")
        self.assertEqual(scan(self.folder).skipped, ())

    def test_hdr_is_read_from_the_transfer(self) -> None:
        for transfer, expected in (("arib-std-b67", True), ("smpte2084", True), ("bt709", False), (None, False)):
            with self.subTest(transfer=transfer):
                self.probed["a.mp4"] = (0, answer(**({"color_transfer": transfer} if transfer else {})), "")
                touch(self.folder / "a.mp4", b"clip")
                self.assertEqual([clip.is_hdr for clip in scan(self.folder).clips], [expected])

    def test_missing_tool_is_not_the_fault_of_a_clip(self) -> None:
        touch(self.folder / "good.mp4")
        self.which.return_value = None
        with self.assertRaisesRegex(RuntimeError, "ffmpeg and ffprobe not found in PATH"):
            scan(self.folder)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class ScanTests(unittest.TestCase):
    def test_fake_60_fps_is_exposed(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, filters in (("fake.mp4", "fps=60"), ("real.mp4", "null")):
            source = f"testsrc2=size=320x180:rate={30 if name == 'fake.mp4' else 60}:duration=1"
            command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-vf", filters, str(folder / name)]
            subprocess.run(command, check=True)
        fake, real = scan(folder).clips
        self.assertEqual((fake.fps, round(fake.real_fps), fake.repeats_frames), (60, 30, True))
        self.assertEqual((real.fps, round(real.real_fps), real.repeats_frames), (60, 60, False))
        self.assertEqual((real.width, real.height, real.cropped_width(VERTICAL)), (320, 180, 101))

    def test_playlist_with_the_name_of_a_video_stays_closed(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = "testsrc2=size=320x180:rate=30:duration=2"
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-movflags", "+faststart+dash"]
        subprocess.run([*command, str(folder / "good.mp4")], check=True)
        touch(folder / "list.mp4", DASH_LIST.format("good.mp4").encode())
        footage = scan(folder)
        self.assertEqual([clip.name for clip in footage.clips], ["good.mp4"])
        self.assertRegex("".join(footage.skipped), "list.mp4 is left out .* not a video")

    def test_folder_without_recordings_is_empty(self) -> None:
        self.assertEqual(scan(Path(self.enterContext(tempfile.TemporaryDirectory()))), Footage())

    def test_half_copied_and_soundless_files_are_told_from_a_good_clip(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, source in (
            ("good.mp4", ("-i", "testsrc2=size=320x180:rate=30:duration=10", "-movflags", "+faststart")),
            ("tail.mp4", ("-i", "testsrc2=size=320x180:rate=30:duration=2")),
            ("sound.mp4", ("-i", "sine=duration=1")),
        ):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", *source, str(folder / name)], check=True)
        content = (folder / "good.mp4").read_bytes()
        touch(folder / "half.mp4", content[: len(content) // 6])
        tail = folder / "tail.mp4"
        touch(tail, tail.read_bytes()[: tail.stat().st_size // 2])
        footage = scan(folder)
        self.assertEqual([clip.name for clip in footage.clips], ["good.mp4"])
        for line, name, reason in zip(
            footage.skipped,
            ("half.mp4", "sound.mp4", "tail.mp4"),
            ("not fully copied", "no video stream", "not fully copied"),
            strict=True,
        ):
            self.assertIn(name, line)
            self.assertIn(reason, line)


if __name__ == "__main__":
    unittest.main()
