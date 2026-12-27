import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit.delivery.video_input import video_input
from reelskit.film import clips
from reelskit.film.clips import (
    Part,
    Source,
    chains,
    clip_notes,
    clip_problems,
    inputs,
    layers,
    read_source,
    scaled,
    sound_tracks,
)
from reelskit.film.spec import Clip, FilmSpec
from reelskit.film.stabilize import Plan
from reelskit.film.validation import validate_film
from reelskit.sound.loudness import Loudness
from support import FONT, film_spec, scene, touch

CLIP = "work/assets/video/clip.mp4"
PICTURE = {"codec_type": "video", "width": 1920, "height": 1080, "disposition": {"attached_pic": 0}}
SOUND = {"codec_type": "audio", "disposition": {"attached_pic": 0}}
STEADY = Plan(((0.0, 0.0, 0.0), (1.0, 2.0, 0.0)), 0.9, 0.5, 0.5)
HDR = {"color_space": "bt2020nc", "color_primaries": "bt2020", "color_transfer": "arib-std-b67"}


def answer(*streams: dict[str, Any], **container: str) -> str:
    return json.dumps({"streams": streams, "format": container})


def source(**changes: Any) -> Source:
    facts: dict[str, Any] = {"file": Path("clip.mp4"), "size": (1920, 1080), "duration": 10}
    return Source(**facts | changes)


def part(frames: range = range(60), video: Source | None = None, **clip: Any) -> Part:
    return Part(Clip(CLIP, **clip), video or source(), frames)


def clip_film(**clip: Any) -> FilmSpec:
    return film_spec(scenes=[{"start": 0, "end": 4, "clip": {"file": CLIP} | clip}])


class ToolTestCase(unittest.TestCase):
    """The answers of ffmpeg and ffprobe are replaced, so the tests run without them."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / FONT)
        self.which = self.enterContext(mock.patch("shutil.which", return_value="tool"))
        self.process = self.enterContext(mock.patch("subprocess.run", side_effect=self.run_tool))
        self.answers = [answer(PICTURE | {"duration": "10"})]
        self.filters = " ... zscale V->V text\n ... tonemap V->V text\n"
        self.code = 0

    def run_tool(self, command: list[str], **_: object) -> CompletedProcess[str]:
        if "-filters" in command:
            return CompletedProcess(command, 0, self.filters, "")
        return CompletedProcess(command, self.code, self.answers.pop(0) if self.answers else "", "")


class SourceTests(ToolTestCase):
    def read(self, *answers: str) -> Source:
        self.answers = list(answers)
        return read_source(Path("clip.mp4"))

    def test_picture_color_and_sound_are_read(self) -> None:
        phone = self.read(answer(PICTURE | HDR | {"duration": "10.5"}, SOUND, duration="11"))
        self.assertEqual((phone.size, phone.duration, phone.has_sound, phone.is_hdr), ((1920, 1080), 10.5, True, True))
        plain = self.read(answer(PICTURE | {"color_space": "unknown", "color_transfer": "bt709"}, duration="3"))
        self.assertEqual((plain.matrix, plain.transfer, plain.primaries), (None, "bt709", None))
        self.assertEqual((plain.duration, plain.has_sound, plain.has_wide_colors), (3, False, False))

    def test_phone_picture_on_its_side_is_measured_upright(self) -> None:
        for sides, upright in (
            ([], (1920, 1080)),
            ([{"rotation": -90}], (1080, 1920)),
            ([{"rotation": 180}], (1920, 1080)),
        ):
            with self.subTest(sides=sides):
                found = self.read(answer(PICTURE | {"side_data_list": sides}, duration="3"))
                self.assertEqual((found.size, found.upright_size), ((1920, 1080), upright))

    def test_length_counts_from_the_start_of_the_file(self) -> None:
        late = PICTURE | {"start_time": "1.5", "duration": "4"}
        self.assertEqual(self.read(answer(late, SOUND, start_time="1.4", duration="6")).duration, 4.1)

    def test_missing_length_is_the_time_of_the_last_frame(self) -> None:
        self.assertEqual(self.read(answer(PICTURE), "0.000000\n2.000000,\nN/A\n1.966000\n").duration, 2)
        self.assertEqual(self.read(answer(PICTURE), "").duration, 0)

    def test_cover_of_a_song_is_not_a_video(self) -> None:
        cover = PICTURE | {"disposition": {"attached_pic": 1}}
        with self.assertRaisesRegex(ValueError, r"clip\.mp4 has no picture, it is not a video"):
            self.read(answer(SOUND, cover, duration="60"))

    def test_damaged_file_is_named(self) -> None:
        self.code = 1
        with self.assertRaisesRegex(ValueError, r"cannot read clip\.mp4, it is damaged, not fully copied or not a"):
            self.read("")


class PictureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch("reelskit.film.libplacebo.is_usable", return_value=False))

    def chain(self, item: Part, fps: int = 30) -> str:
        return chains([item], 0, (1080, 1920), fps)[0]

    def test_reading_starts_a_moment_before_the_part(self) -> None:
        for from_s, options in ((0, []), (1.5, []), (3.25, ["-noaccurate_seek", "-ss", "2.250000"])):
            with self.subTest(from_s=from_s):
                self.assertEqual(inputs([part(from_s=from_s)]), [*options, *video_input(Path("clip.mp4"))])

    def test_part_fills_the_frames_of_its_scene(self) -> None:
        for from_s, fps, shift in ((0, 30, "+0.006667"), (1.5, 50, "-1.496000"), (3.25, 25, "-0.992000")):
            with self.subTest(from_s=from_s, fps=fps):
                graph = self.chain(part(range(30, 90), from_s=from_s), fps)
                self.assertTrue(graph.startswith(f"[0:V:0]setpts=PTS{shift}/TB,fps={fps}:start_time=0,"), graph)
                place = "tpad=stop=-1:stop_mode=clone,trim=end_frame=60,setpts=PTS+30[clip0]"
                self.assertTrue(graph.endswith(f",{place}"), graph)

    def test_cover_is_cropped_and_contain_keeps_the_whole_picture(self) -> None:
        cover, contain = (self.chain(part(fit=fit)) for fit in ("cover", "contain"))
        self.assertIn("scale=w=max(1080\\,round(1920*dar)):h=max(1920\\,round(1080/dar)):", cover)
        self.assertIn("crop=1080:1920", cover)
        self.assertIn("scale=w=min(1080\\,round(1920*dar)):h=min(1920\\,round(1080/dar)):", contain)
        self.assertNotIn("crop", contain)

    def test_clip_with_its_own_place_is_not_higher_than_the_space_below_it(self) -> None:
        for fill in (None, "blur"):
            with self.subTest(fill=fill):
                graph = self.chain(part(fit="contain", fill=fill, y=1400))
                self.assertIn("scale=w=min(1080\\,round(520*dar)):h=min(520\\,round(1080/dar)):", graph)

    def test_filled_clip_covers_the_frame_and_another_one_stands_at_its_place(self) -> None:
        clip_parts = [part(), part(fit="contain", y=640), part(fit="contain", fill="blur", y=640)]
        tops = [layer.split(":")[1] for layer in layers(clip_parts)]
        self.assertEqual(tops, ["y=(H-h)/2", "y=640", "y=0"])
        blurred = self.chain(clip_parts[2])
        self.assertIn("overlay=x=(W-w)/2:y=640:", blurred)
        self.assertTrue(blurred.endswith("trim=end_frame=60,setpts=PTS+0[clip0]"), blurred)

    def test_clip_moves_with_the_size_of_the_render(self) -> None:
        spec = film_spec(scenes=[scene(), scene(clip={"file": CLIP, "fit": "contain", "y": 640})])
        shown = scaled([part(fit="contain", y=640)], spec.scaled(2))
        self.assertEqual(layers(shown), ["[clip0]overlay=x=(W-w)/2:y=1280:eof_action=pass:format=rgb"])

    def test_missing_color_tags_follow_the_kind_of_the_video(self) -> None:
        for size, matrix in (
            ((1024, 576), "smpte170m"),
            ((576, 1024), "smpte170m"),
            ((1279, 576), "smpte170m"),
            ((1280, 576), "bt709"),
            ((1024, 577), "bt709"),
            ((1080, 1920), "bt709"),
        ):
            with self.subTest(size=size):
                tags = f"setparams=colorspace={matrix}:color_primaries=bt709:color_trc=bt709,"
                self.assertIn(tags, self.chain(part(video=source(size=size))))
        hdr = self.chain(part(video=source(size=(640, 360), transfer="smpte2084")))
        self.assertIn("setparams=colorspace=bt2020nc:color_primaries=bt2020,", hdr)
        stated = source(matrix="bt709", primaries="bt709", transfer="bt709")
        self.assertNotIn("setparams", self.chain(part(video=stated)))

    def test_colors_are_converted_before_the_picture_is_scaled(self) -> None:
        graph = self.chain(part(video=source(transfer="arib-std-b67")))
        steps = [graph.index(name) for name in (",fps=", ",setparams=", ",tonemap=", ",scale=", ",crop=", ",tpad=")]
        self.assertEqual(steps, sorted(steps))

    def test_shake_is_taken_away_between_the_colors_and_the_size(self) -> None:
        phone = source(transfer="arib-std-b67")
        graph = chains([part(), replace(part(video=phone), plan=STEADY)], 0, (1080, 1920), 30)
        self.assertNotIn("vidstabtransform", graph[0])
        names = (",fps=", ",tonemap=", ",format=yuv420p|yuv422p|yuv444p,vidstabtransform=input=clip1.trf:", ",scale=w=")
        steps = [graph[1].index(name) for name in names]
        self.assertEqual(steps, sorted(steps))

    def test_only_hdr_is_tone_mapped(self) -> None:
        wide = self.chain(part(video=source(primaries="smpte432")))
        self.assertIn("zscale=p=bt709", wide)
        self.assertNotIn("tonemap", wide)
        self.assertNotIn("zscale", self.chain(part()))

    def test_clips_are_numbered_after_the_other_inputs(self) -> None:
        graphs = chains([part(), part()], 1, (1080, 1920), 30)
        self.assertEqual([graph[:8] for graph in graphs], ["[1:V:0]s", "[2:V:0]s"])
        self.assertEqual([graph[-7:] for graph in graphs], ["[clip0]", "[clip1]"])


class StabilizeTests(unittest.TestCase):
    def test_only_a_shown_clip_that_asks_for_it_is_measured(self) -> None:
        items = [part(), part(stabilize=True), part(range(3, 3), stabilize=True), part(stabilize=0)]
        with mock.patch.object(clips, "steady", return_value=STEADY) as steady:
            planned = clips.steadied(items, Path("work"), 30)
        self.assertEqual([item.plan for item in planned], [None, STEADY, None, None])
        steady.assert_called_once()
        shot, asked, root, _ = steady.call_args.args
        self.assertEqual((asked, root, shot.frames, shot.fps), (0.5, Path("work"), 60, 30))
        self.assertEqual(shot.opening, inputs([part()]))
        self.assertTrue(chains([part()], 0, (9, 9), 30)[0].startswith(f"[0:V:0]{','.join(shot.frame_rate)},"))

    def test_moves_are_saved_under_the_number_of_the_clip(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        clips.save_moves([part(), replace(part(), plan=STEADY)], folder)
        self.assertEqual([file.name for file in folder.iterdir()], ["clip1.trf"])

    def test_failure_of_ffmpeg_shows_its_message(self) -> None:
        failed = CompletedProcess([], 1, "", "no such file")
        with mock.patch("subprocess.run", return_value=failed), self.assertRaisesRegex(RuntimeError, "no such file"):
            clips._run(["-i", "a.mp4"], Path("folder"))


class SoundTests(unittest.TestCase):
    def tracks(self, loudness: float, *parts: Part) -> list[str]:
        measured = Loudness(loudness, -3, 1, -30, 0)
        with (
            mock.patch("reelskit.film.clips.save_sound") as self.saved,
            mock.patch("reelskit.film.soundtrack.analyse", return_value=measured),
            mock.patch("reelskit.film.soundtrack._length", return_value=2),
        ):
            return [track.filters for track in sound_tracks(parts, 30, -14, Path("sound"))]

    def test_muted_clips_and_scenes_without_a_frame_have_no_track(self) -> None:
        self.assertEqual(self.tracks(-20, part(), part(range(3, 3), volume=1)), [])

    def test_sound_starts_with_its_scene_after_its_volume(self) -> None:
        filters = self.tracks(-20, part(), part(range(45, 105), from_s=1, volume=0.2))[0]
        self.assertIn("loudnorm=I=-14:", filters)
        self.assertLess(filters.index("volume=0.2"), filters.index("adelay=72000S:all=1"))
        arguments = self.saved.call_args.args[0]
        cut = ["-ss", "1.000000", "-t", "2.000000", *video_input(Path("clip.mp4"))]
        self.assertEqual(arguments[: len(cut)], cut)

    def test_sound_follows_the_time_stamps_of_the_clip(self) -> None:
        self.tracks(-20, part(volume=1))
        self.assertTrue(self.saved.call_args.args[0][-1].startswith("aresample=48000:async=1000:first_pts=0,"))

    def test_sound_of_a_short_scene_is_long_enough_to_be_measured(self) -> None:
        self.tracks(-20, part(range(3), volume=1))
        self.assertIn("apad=whole_dur=0.500000", self.saved.call_args.args[0][-1])

    def test_silent_part_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r"the used part of clip\.mp4 is silent, set its volume to 0"):
            self.tracks(-math.inf, part(volume=1))


class ProblemTests(ToolTestCase):
    def problems(self, spec: FilmSpec, *, present: bool = True) -> list[str]:
        if present:
            touch(self.root / CLIP)
        return validate_film(spec, self.root)

    def test_clip_shorter_than_its_scene_is_reported_with_both_lengths(self) -> None:
        self.assertEqual(
            self.problems(clip_film(from_s=7.65)),
            [
                f"scene 1: the clip {CLIP} is shorter than its scene: 2.35 s are left after from_s 7.65, the scene "
                "lasts 4 s. Shorten the scene, lower from_s or use a longer clip"
            ],
        )
        self.answers = [answer(PICTURE | {"duration": "10"})]
        self.assertIn("0.00 s are left after from_s 99", self.problems(clip_film(from_s=99))[0])

    def test_clip_may_end_one_frame_early(self) -> None:
        for duration, count in (("4", 0), ("3.966667", 0), ("3.96", 1)):
            with self.subTest(duration):
                self.answers = [answer(PICTURE | {"duration": duration})]
                self.assertEqual(len(self.problems(clip_film())), count)

    def test_missing_and_damaged_files_are_named(self) -> None:
        message = f"scene 1: missing clip file: {CLIP} (put it in work/assets/video)"
        self.assertEqual(self.problems(clip_film(), present=False), [message])
        self.code = 1
        self.assertIn("scene 1: cannot read clip.mp4", self.problems(clip_film())[0])

    def test_place_and_image_of_a_fill_are_checked_with_the_scene(self) -> None:
        fill = {"fit": "contain", "fill": "image", "fill_image": "work/assets/photos/wall.jpg", "y": 1800}
        self.assertEqual(
            self.problems(clip_film(**fill)),
            [
                "scene 1: the y of the clip is 1800, it must be from 0 to 1720 px",
                "scene 1: missing fill image: work/assets/photos/wall.jpg (put it in work/assets/photos)",
            ],
        )

    def test_volume_needs_a_clip_with_sound(self) -> None:
        self.assertEqual(
            self.problems(clip_film(volume=0.5)), [f"scene 1: the clip {CLIP} has no sound, set its volume to 0"]
        )
        self.answers = [answer(PICTURE | {"duration": "10"}, SOUND)]
        self.assertEqual(self.problems(clip_film(volume=0.5)), [])

    def test_hdr_clip_needs_the_filters_that_convert_it(self) -> None:
        for filters, missing in ((" .. tonemap V->V x\n", "zscale"), ("", "zscale and tonemap"), (self.filters, "")):
            with self.subTest(missing=missing):
                self.filters, self.answers = filters, [answer(PICTURE | HDR | {"duration": "10"})]
                found = "".join(self.problems(clip_film()))
                self.assertIn(f"this ffmpeg has no {missing} to convert them" if missing else "", found)
                self.assertEqual(bool(found), bool(missing))

    def test_stabilized_clip_needs_both_filters(self) -> None:
        found = {" ... vidstabdetect V->V x\n": "vidstabtransform", "": "vidstabdetect and vidstabtransform"}
        for filters, missing in found.items():
            with self.subTest(missing=missing):
                self.filters, self.answers = filters, [answer(PICTURE | {"duration": "10"})]
                message = (
                    f"scene 1: the clip {CLIP} cannot be stabilized, because this ffmpeg has no {missing}. "
                    "Install a full build of ffmpeg or set stabilize to false"
                )
                self.assertEqual(self.problems(clip_film(stabilize=0.3)), [message])
        for value in (False, 0):
            self.answers = [answer(PICTURE | {"duration": "10"})]
            self.assertEqual(self.problems(clip_film(stabilize=value)), [])

    def test_wrong_strength_names_its_scene(self) -> None:
        with self.assertRaisesRegex(
            ValueError, "scenes item 1: clip: stabilize must be true, false or a number from 0"
        ):
            clip_film(stabilize="strong")

    def test_check_without_ffmpeg_says_what_it_left_out(self) -> None:
        self.assertEqual(clip_notes(clip_film()), [])
        self.which.side_effect = lambda name: None if name == "ffprobe" else name
        self.assertEqual(self.problems(clip_film(from_s=99)), [])
        note = "ffprobe not found in PATH, so the length, sound and colors of the clips were not checked"
        self.assertEqual(clip_notes(clip_film()), [note])
        self.assertEqual(clip_notes(film_spec()), [])
        self.process.assert_not_called()
        self.assertEqual(clip_problems(film_spec(), self.root), [])

    def test_render_without_ffprobe_is_explained(self) -> None:
        self.which.return_value = None
        self.assertEqual(clips.read_parts(film_spec(), self.root), [])
        with self.assertRaisesRegex(RuntimeError, "ffprobe was not found in PATH, a film with clips needs it"):
            clips.read_parts(clip_film(), self.root)


if __name__ == "__main__":
    unittest.main()
