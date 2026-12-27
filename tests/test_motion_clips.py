import json
import os
import subprocess
import tempfile
import threading
import unittest
from collections import namedtuple
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import quote

from reelskit.delivery.video_input import video_input
from reelskit.film.stabilize import Plan
from reelskit.motion import clips
from reelskit.motion.access import OUTSIDE, Access, film_access
from reelskit.motion.camera import MotionError
from reelskit.motion.clips import ClipPictures, Cut, Recording
from reelskit.motion.spec import MotionSpec
from support import link, touch

PAGE = "work/projects/demo/film/index.html"
CACHE = "work/projects/demo/.cache/clips"
Usage = namedtuple("Usage", "total used free")


def cut(**changes: Any) -> Cut:
    values: dict[str, Any] = {"start": 2.0, "speed": 1.0, "fps": 30, "pictures": (0, 1, 2)}
    return Cut('clip("a.mp4")', Path("a.mp4"), **values | changes)


def page_clip(**changes: Any) -> dict[str, Any]:
    clip = {"name": 'clip("../assets/a.mp4")', "path": "/work/projects/demo/assets/a.mp4", "from": 1, "speed": 2}
    return clip | {"stabilize": False, "pictures": [2, 0, 1]} | changes


def answer(stream: dict[str, Any], **file: str) -> dict[str, Any]:
    return {"streams": [{"width": 1920, "height": 1080} | stream], "format": file}


class SizeTests(unittest.TestCase):
    def test_picture_covers_the_film_and_is_never_enlarged(self) -> None:
        for recording, expected in (
            (Recording(2160, 3840), (1080, 1920)),
            (Recording(3840, 2160), (3413, 1920)),
            (Recording(1080, 4000), (1080, 4000)),
            (Recording(640, 360), (640, 360)),
        ):
            with self.subTest(recording=recording):
                self.assertEqual(recording.cover(1080, 1920), expected)

    def test_file_facts_describe_the_picture_that_a_player_shows(self) -> None:
        for stream, expected in (
            ({}, (1920, 1080)),
            ({"side_data_list": [{"rotation": -90}]}, (1080, 1920)),
            ({"side_data_list": [{}, {"rotation": 180}]}, (1920, 1080)),
            ({"width": 1440, "sample_aspect_ratio": "4:3"}, (1920, 1080)),
            ({"sample_aspect_ratio": "0:1"}, (1920, 1080)),
        ):
            with self.subTest(stream=stream):
                facts = clips._facts(answer(stream))
                self.assertEqual((facts.width, facts.height), expected)

    def test_filters_get_the_stored_pixels_turned_upright(self) -> None:
        oblong = {"width": 1440, "sample_aspect_ratio": "4:3"}
        for stream, expected in (
            (oblong, (1440, 1080)),
            (oblong | {"side_data_list": [{"rotation": 90}]}, (1080, 1440)),
        ):
            with self.subTest(stream=stream):
                self.assertEqual(clips._facts(answer(stream)).pixels, expected)

    def test_end_of_the_picture_is_counted_from_the_start_of_the_file(self) -> None:
        for stream, file, start, end in (
            ({"start_time": "1.5", "duration": "4"}, {"start_time": "1", "duration": "9"}, 1, 4.5),
            ({}, {"start_time": "0", "duration": "9"}, 0, 9),
            ({}, {}, 0, float("inf")),
        ):
            with self.subTest(stream=stream, file=file):
                facts = clips._facts(answer(stream, **file))
                self.assertEqual((facts.start, facts.end), (start, end))

    def test_phone_hdr_is_recognized(self) -> None:
        transfers = ("arib-std-b67", "smpte2084", "bt709", None)
        self.assertEqual([Recording(1, 1, transfer=name).is_hdr for name in transfers], [True, True, False, False])


class MomentTests(unittest.TestCase):
    def test_open_shutter_is_checked_at_both_ends(self) -> None:
        for samples, expected in ((1, [0.1]), (2, [0.1, 0.125]), (5, [0.1, 0.14])):
            with self.subTest(samples=samples):
                spec = MotionSpec(PAGE, 3, fps=10, samples=samples)
                moments = clips.shown_moments(spec, range(1, 2))
                self.assertEqual([round(time, 6) for time in moments], expected)

    def test_picture_number_gives_its_second_in_the_file(self) -> None:
        self.assertAlmostEqual(cut(start=2, speed=0.5).second(60), 3)

    def test_far_pictures_are_cut_separately(self) -> None:
        for pictures, expected in (
            ((0, 1, 2), [range(3)]),
            ((0, 30, 61), [range(31), range(61, 62)]),
            ((5,), [range(5, 6)]),
        ):
            with self.subTest(pictures=pictures):
                self.assertEqual(cut(pictures=pictures).runs(), expected)


class FileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / PAGE)
        touch(self.root / "work/projects/demo/data/motion.json")

    def access(self, page: str = PAGE, *allow_folders: str) -> Access:
        return film_access(self.root, page, allow_folders)

    def test_page_can_read_the_cache_that_it_gets(self) -> None:
        touch(self.root / "data/motion.json")
        link(self.root / "work/projects/linked", self.root / "work/projects/demo")
        for page, folders, expected in (
            (PAGE, (), CACHE),
            ("work/projects/linked/film/index.html", (), "work/projects/linked/.cache/clips"),
            ("work/assets/intro/index.html", (), "work/assets/intro/.cache/clips"),
            ("brand/film/index.html", ("brand",), "brand/film/.cache/clips"),
        ):
            with self.subTest(page=page):
                cache = clips.cache_folder(page, self.root)
                self.assertEqual(cache, Path(expected))
                picture = touch(self.root / cache / "reels-1/0/000000.jpg")
                address = f"/{picture.relative_to(self.root).as_posix()}"
                self.assertTrue(self.access(page, *folders).find(address).samefile(picture))

    def test_address_of_the_page_becomes_a_file(self) -> None:
        file = touch(self.root / "work/50% C#/zdjęcie 1.mp4")
        clip = page_clip(path="/work/50%25%20C%23/zdj%C4%99cie%201.mp4")
        found = clips.read_cut(clip, self.access(PAGE, "work/50% C#"), 30)
        self.assertEqual(found.file, file.resolve())
        self.assertEqual((found.start, found.speed, found.pictures), (1, 2, (0, 1, 2)))

    def test_clip_follows_the_folder_rules_of_the_page(self) -> None:
        touch(self.root / "work/projects/client/video 1.mp4")
        with self.assertRaises(MotionError) as error:
            clips.read_cut(page_clip(path="/work/projects/client/video%201.mp4"), self.access(), 30)
        message = f'cannot load work/projects/client/video 1.mp4 of clip("../assets/a.mp4"): {OUTSIDE}'
        self.assertEqual(str(error.exception), message)

    def test_missing_clip_is_named(self) -> None:
        with self.assertRaises(MotionError) as error:
            clips.read_cut(page_clip(), self.access(), 30)
        self.assertEqual(
            str(error.exception),
            'clip("../assets/a.mp4"): there is no file work/projects/demo/assets/a.mp4. '
            "Put the video there or correct the path, which starts at the folder of the film page",
        )

    def test_file_outside_the_folder_of_reels_is_refused(self) -> None:
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / "private.mp4"
        touch(outside)
        paths = [f"/../{outside.parent.name}/private.mp4", outside.as_uri().removeprefix("file://")]
        if os.name == "nt":
            drive, rest = outside.as_posix().split(":")
            paths += [f"/..%5C{outside.parent.name}%5Cprivate.mp4", f"/%5C%5Clocalhost%5C{drive}$%5C{quote(rest[1:])}"]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(MotionError):
                clips.read_cut(page_clip(path=path), self.access(), 30)

    def test_unusable_file_is_explained(self) -> None:
        empty = json.dumps({"streams": [], "format": {}})
        for program, code, output, reason in (
            (None, 0, "", "ffprobe was not found in PATH"),
            ("ffprobe", 1, "", "is damaged, not fully copied or not a video"),
            ("ffprobe", 0, empty, "has no video stream"),
        ):
            result = subprocess.CompletedProcess([], code, output, "")
            with (
                self.subTest(reason=reason),
                mock.patch("shutil.which", return_value=program),
                mock.patch("subprocess.run", return_value=result),
                self.assertRaisesRegex(MotionError, reason),
            ):
                clips.read_recording(cut())

    def test_ffmpeg_and_ffprobe_open_the_file_without_playlists(self) -> None:
        result = subprocess.CompletedProcess([], 0, json.dumps(answer({})), "")
        with mock.patch("shutil.which"), mock.patch("subprocess.run", return_value=result) as ffprobe:
            clips.read_recording(cut())
        for command in (
            ffprobe.call_args.args[0],
            clips.cut_arguments(cut(), Recording(1080, 1920), (1080, 1920), range(1), Path("out")),
        ):
            self.assertIn(" ".join(video_input(Path("a.mp4"))), " ".join(command))

    def test_clip_that_ends_too_early_gives_the_longest_duration(self) -> None:
        clips.require_length(cut(pictures=(0, 29)), Recording(1, 1, end=3))
        clips.require_length(cut(pictures=(0, 29)), Recording(1, 1, end=2.98))
        for start, reason in (
            (
                2,
                "is too short: the film needs it up to 3.03 s, but the video ends at 3.00 s. Set duration to 1 or less",
            ),
            (3, "starts too late: from is 3 s, but the video ends at 3.00 s"),
        ):
            with self.subTest(start=start), self.assertRaises(MotionError) as error:
                clips.require_length(cut(start=start, pictures=(0, 30)), Recording(1, 1, end=3))
            self.assertIn(f'clip("a.mp4") {reason}', str(error.exception))

    def test_full_disk_stops_the_render_before_the_cut(self) -> None:
        with mock.patch("shutil.disk_usage", return_value=Usage(0, 0, 2_000_000_000)):
            clips.require_space(2e9, self.root)
            with self.assertRaisesRegex(MotionError, r"can take 3\.5 GB, but only 2\.0 GB are free"):
                clips.require_space(3.5e9, self.root)


class ArgumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch("reelskit.film.libplacebo.is_usable", return_value=False))

    def arguments(self, recording: Recording, run: range = range(30, 60), target: str = "out") -> list[str]:
        return clips.cut_arguments(cut(speed=0.5), recording, (1080, 1920), run, Path(target))

    def test_every_run_counts_from_the_time_stamps_of_the_file(self) -> None:
        arguments = self.arguments(Recording(1080, 1920, start=1))
        filters = arguments[arguments.index("-vf") + 1]
        self.assertEqual(arguments[arguments.index("-ss") + 1], "2.500000")
        self.assertIn("-copyts", arguments)
        self.assertIn("setpts=(PTS-3000000)/0.5-3333,fps=30:round=up:start_time=1.000000,", filters)
        self.assertEqual(arguments[arguments.index("-frames:v") + 1], "30")
        self.assertEqual(arguments[arguments.index("-start_number") + 1], "30")

    def test_run_never_starts_later_than_its_first_picture(self) -> None:
        for picture, expected in ((119, "start_time=3.966666,"), (120, "start_time=4.000000,")):
            with self.subTest(picture=picture):
                filters = " ".join(self.arguments(Recording(9, 9), range(picture, picture + 1)))
                self.assertIn(expected, filters)

    def test_every_scaling_is_exact(self) -> None:
        for transfer in (None, "smpte2084"):
            with self.subTest(transfer=transfer):
                filters = self.arguments(Recording(1080, 1920, transfer=transfer))
                self.assertEqual(filters[filters.index("-vf") + 1].count("accurate_rnd+bitexact"), 2)

    def test_colors_are_converted_before_the_picture_is_scaled(self) -> None:
        arguments = self.arguments(Recording(1080, 1920, transfer="smpte2084"))
        filters = arguments[arguments.index("-vf") + 1]
        steps = [filters.index(name) for name in (",fps=", ",tonemap=", ",scale=1080:1920:", ",format=yuvj444p")]
        self.assertEqual(steps, sorted(steps))

    def test_shake_is_taken_away_between_the_colors_and_the_size(self) -> None:
        recording, run = Recording(1080, 1920, transfer="smpte2084"), range(3)
        for strength, expected in ((0.5, True), (0.0, False)):
            with self.subTest(strength=strength):
                arguments = clips.cut_arguments(cut(stabilize=strength), recording, (1080, 1920), run, Path("out"))
                filters = arguments[arguments.index("-vf") + 1]
                self.assertEqual("vidstabtransform=input=moves.trf:" in filters, expected)
        names = (",fps=", ",tonemap=", ",vidstabtransform=", ",scale=1080:1920:")
        filters = " ".join(clips.cut_arguments(cut(stabilize=1), recording, (1080, 1920), run, Path("out")))
        self.assertEqual(sorted(names, key=filters.index), list(names))

    def test_only_hdr_is_tone_mapped(self) -> None:
        for transfer, expected in (("arib-std-b67", True), ("smpte2084", True), ("bt709", False)):
            with self.subTest(transfer=transfer):
                self.assertEqual("tonemap" in " ".join(self.arguments(Recording(9, 9, transfer=transfer))), expected)

    def test_wide_colors_are_converted_without_tone_mapping(self) -> None:
        filters = " ".join(self.arguments(Recording(1080, 1920, primaries="smpte432")))
        self.assertIn("zscale=p=bt709", filters)
        self.assertNotIn("tonemap", filters)

    def test_missing_tags_are_added_only_to_a_clip_that_is_converted(self) -> None:
        for transfer, expected in ((None, False), ("smpte2084", True)):
            with self.subTest(transfer=transfer):
                filters = " ".join(self.arguments(Recording(1080, 1920, transfer=transfer)))
                self.assertEqual("setparams=colorspace=bt2020nc:color_primaries=bt2020," in filters, expected)
                self.assertEqual("setparams" in filters, expected)

    def test_only_an_hd_picture_without_a_matrix_is_read_as_bt709(self) -> None:
        for matrix, expected in ((None, True), ("smpte170m", False)):
            with self.subTest(matrix=matrix):
                filters = " ".join(self.arguments(Recording(1080, 1920, matrix=matrix)))
                self.assertEqual("in_color_matrix=bt709" in filters, expected)

    def test_percent_sign_in_a_folder_is_not_a_number(self) -> None:
        self.assertEqual(self.arguments(Recording(9, 9), target="50% off")[-1], "50%% off/%06d.jpg")


class PrepareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "work/projects/demo/data/motion.json")
        touch(self.root / "work/projects/demo/assets/a.mp4")
        self.recording = Recording(1080, 1920)
        self.enterContext(mock.patch.object(clips, "read_recording", side_effect=lambda _: self.recording))
        self.camera = mock.Mock()
        self.camera.list_clips.return_value = [page_clip()]
        self.commands: list[list[str]] = []
        self.missing: set[int] = set()

    def run_ffmpeg(self, arguments: list[str], folder: Path) -> None:
        self.commands.append(arguments)
        first, count = (int(arguments[arguments.index(name) + 1]) for name in ("-start_number", "-frames:v"))
        for picture in set(range(first, first + count)) - self.missing:
            touch(Path(arguments[-1]).parent / f"{picture:06d}.jpg")

    def open_folder(self, cache: Path) -> str:
        folder = cache / "reels-1"
        folder.mkdir(parents=True)
        return str(folder)

    def pictures(self, **changes: Any) -> ClipPictures:
        values: dict[str, Any] = {"run": self.run_ffmpeg, "open_folder": self.open_folder, "check": lambda: None}
        return ClipPictures(MotionSpec(PAGE, 3), self.root, 1.0, [0.0, 0.1], **values | changes)

    def test_page_gets_the_address_of_the_cut_pictures(self) -> None:
        self.assertEqual(self.pictures().prepare(self.camera), f"/{CACHE}/reels-1")
        self.camera.list_clips.assert_called_once_with([0.0, 0.1])
        names = [file.name for file in sorted((self.root / CACHE / "reels-1/0").iterdir())]
        self.assertEqual(names, ["000000.jpg", "000001.jpg", "000002.jpg"])

    def test_clip_that_is_never_shown_is_not_cut(self) -> None:
        self.camera.list_clips.return_value = [page_clip(pictures=[])]
        self.assertEqual(self.pictures(open_folder=mock.Mock(side_effect=AssertionError)).prepare(self.camera), "")
        self.assertEqual(self.commands, [])

    def test_film_does_not_replace_its_own_clip(self) -> None:
        clip = self.root / "work/projects/demo/assets/a.mp4"
        for out in (clip, self.root / "out/film.mp4"):
            pictures = self.pictures(out=out)
            if out == clip:
                self.assertRaisesRegex(ValueError, "Choose another --out", pictures.prepare, self.camera)
                self.assertEqual(self.commands, [])
            else:
                pictures.prepare(self.camera)

    def stabilized(self, *shown: int, whole_film: Sequence[int], **changes: Any) -> mock.Mock:
        """Prepare a film with a shaky clip and return the replaced measurement."""
        self.camera.list_clips.side_effect = [
            [page_clip(stabilize=0.4, pictures=pictures), page_clip()] for pictures in (list(shown), list(whole_film))
        ]
        self.recording = Recording(1080, 1920, pixels=(1080, 1920))
        planned = Plan(tuple((float(n), 0.0, 0.0) for n in range(max(whole_film) + 1)), 0.9, 0.4, 0.4)
        with mock.patch.object(clips, "steady", return_value=planned) as steady:
            self.pictures(**changes).prepare(self.camera)
        return steady

    def test_preview_plans_the_shaky_clip_over_the_whole_film(self) -> None:
        report = mock.Mock()
        steady = self.stabilized(1, 2, whole_film=range(80), on_steady=report)
        self.assertEqual(self.camera.list_clips.call_args_list[0], mock.call([0.0, 0.1]))
        others = self.camera.list_clips.call_args_list[1].args[0]
        self.assertEqual({0.0, 0.1, *others}, set(clips.shown_moments(MotionSpec(PAGE, 3), range(90))))
        self.assertFalse({0.0, 0.1} & set(others))
        steady.assert_called_once()
        shot, asked, root, _ = steady.call_args.args
        self.assertEqual((shot.frames, shot.size, shot.fps, asked, root), (80, (1080, 1920), 30, 0.4, self.root))
        ((name, planned),) = report.call_args.args[0]
        self.assertEqual((name, planned.zoom), ('clip("../assets/a.mp4")', steady.return_value.zoom))

    def test_every_run_gets_the_moves_of_its_own_pictures(self) -> None:
        saved: list[str] = []

        def cut_run(arguments: list[str], folder: Path) -> None:
            moves = folder / clips.MOVES_FILE
            saved.append(moves.read_text(encoding="ascii").partition("\n")[0] if moves.exists() else "none")
            self.run_ffmpeg(arguments, folder)

        self.stabilized(1, 2, 70, whole_film=range(80), run=cut_run)
        self.assertEqual([line.split()[:2] for line in saved], [["0", "1.0000"], ["0", "70.0000"], ["none"]])

    def test_failed_measurement_is_explained(self) -> None:
        for reason, expected in (
            (
                "ffmpeg failed: No such filter: 'vidstabdetect'",
                'clip("../assets/a.mp4") cannot be stabilized, because this ffmpeg has no vidstabdetect and '
                "vidstabtransform. Install a full build of ffmpeg or set stabilize to false",
            ),
            ("ffmpeg failed: Invalid data", 'cannot stabilize clip("../assets/a.mp4"): ffmpeg failed: Invalid data'),
        ):
            self.camera.list_clips.return_value = [page_clip(stabilize=True)]
            self.recording = Recording(1080, 1920, pixels=(1080, 1920))
            with self.subTest(reason=reason), self.assertRaises(MotionError) as error:
                self.pictures(run=mock.Mock(side_effect=MotionError(reason))).prepare(self.camera)
            self.assertEqual(str(error.exception), expected)
            self.assertFalse((self.root / CACHE).exists())

    def test_only_one_browser_has_the_pictures_cut(self) -> None:
        pictures, answers = self.pictures(), []
        threads = [
            threading.Thread(target=lambda: answers.append(pictures.prepare(self.camera)), daemon=True)
            for _ in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(answers, [f"/{CACHE}/reels-1"] * 4)
        self.assertEqual(len(self.commands), 1)

    def test_failed_cut_also_ends_the_wait_of_the_other_browsers(self) -> None:
        self.camera.list_clips.side_effect = MotionError("the film page failed")
        pictures = self.pictures()
        for _ in range(2):
            self.assertRaisesRegex(MotionError, "the film page failed", pictures.prepare, self.camera)
        self.camera.list_clips.assert_called_once()

    def test_stop_ends_the_wait_for_the_pictures(self) -> None:
        pictures = self.pictures(check=mock.Mock(side_effect=KeyboardInterrupt))
        pictures._turn.acquire()
        with mock.patch.object(clips, "WAIT_S", 0.001):
            self.assertRaises(KeyboardInterrupt, pictures.prepare, self.camera)

    def test_errors_of_the_cut_name_the_clip(self) -> None:
        self.missing = {1}
        with self.assertRaisesRegex(MotionError, r'clip\("\.\./assets/a\.mp4"\) has no picture at 1\.07 s'):
            self.pictures().prepare(self.camera)

    def test_errors_of_ffmpeg_are_explained(self) -> None:
        for transfer, reason, expected in (
            (None, "Invalid data", r"^cannot cut .+ into pictures: Invalid data"),
            ("smpte2084", "No such filter: 'zscale'", "has HDR or wide colors, and this ffmpeg has no zscale to"),
            ("smpte2084", "[Parsed_zscale_3] code 3074: no path between colorspaces", " has colors that ffmpeg cannot"),
            ("smpte2084", "Invalid data", r"^cannot cut .+ into pictures: Invalid data"),
        ):
            self.recording = Recording(1080, 1920, transfer=transfer)
            folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
            pictures = self.pictures(
                run=mock.Mock(side_effect=MotionError(reason)), open_folder=lambda _, folder=folder: str(folder)
            )
            with self.subTest(expected=expected), self.assertRaisesRegex(MotionError, expected):
                pictures.prepare(self.camera)


if __name__ == "__main__":
    unittest.main()
