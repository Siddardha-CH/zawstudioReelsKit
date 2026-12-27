import re
import tempfile
import unittest
from contextlib import nullcontext
from itertools import pairwise
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.delivery.timing import Span
from reelskit.film import ffmpeg
from reelskit.film.clips import Part, Source
from reelskit.film.ffmpeg import build_command, build_filter_graph, build_still_command, build_stills_command
from reelskit.film.providers import get_provider
from reelskit.film.soundtrack import Track
from reelskit.film.spec import Clip
from reelskit.standards import DEFAULT_LINE_HEIGHT, FRAME_RATES
from support import film_spec, scene, touch

LOGO = {"x": 340, "y": 560, "w": 400}


def scenes_by_frame(graph: str, frames: int) -> list[list[int]]:
    """Return the numbers of the scenes whose text each frame shows."""
    windows = re.findall(r"scene(\d+)_line0[^;]*enable=gte\(n\\,(\d+)\)\*lt\(n\\,(\d+)\)", graph)
    return [[int(scene) for scene, first, after in windows if int(first) <= n < int(after)] for n in range(frames)]


class FilterGraphTests(unittest.TestCase):
    def test_expressions_escape_commas_and_audio_is_normalized(self) -> None:
        graph = build_filter_graph(film_spec())
        self.assertIn("clip((t-0)/0.4\\,0\\,1)", graph)
        self.assertIn("gte(n\\,120)*lt(n\\,300)", graph)
        self.assertIn("loudnorm=I=-14", graph)
        self.assertIn("[vout]", graph)

    def test_own_track_replaces_the_tone(self) -> None:
        track = Track(Path("song.mp3"), "volume=0.5")
        for spec, number in ((film_spec(), 0), (film_spec(logo="brand/logo.png"), 1)):
            with self.subTest(input=number):
                graph = build_filter_graph(spec, track)
                self.assertIn(f"[{number}:a:0]volume=0.5[aout]", graph)
                self.assertNotIn("sine", graph)
                command = build_command(spec, Path("out.mp4"), track=track)
                self.assertEqual(command.count("-i"), number + 1)
                self.assertLess(command.index("song.mp3"), command.index("-filter_complex"))

    def test_clips_are_painted_below_every_text(self) -> None:
        source, clip = Source(Path("clip.mp4"), (1080, 1920), 9), {"file": "clip.mp4"}
        scenes = [scene(clip=clip), scene(start=2, end=4, clip=clip)]
        for logo, inputs in ((None, []), ("brand/logo.png", ["logo.png"])):
            with self.subTest(logo=logo):
                spec = film_spec(logo=logo, scenes=scenes)
                parts = [Part(Clip("clip.mp4"), source, item.frames(30)) for item in spec.scenes]
                command = build_command(spec, Path("out.mp4"), track=Track(Path("song.mp3"), "anull"), parts=parts)
                files = [value for name, value in pairwise(command) if name == "-i"]
                self.assertEqual(files, [*inputs, "clip.mp4", "clip.mp4", "song.mp3"])
                graph = command[command.index("-filter_complex") + 1]
                self.assertIn(f"[{len(inputs)}:V:0]", graph)
                self.assertIn(f"[{len(inputs) + 2}:a:0]anull[aout]", graph)
                self.assertRegex(graph, r"\[v0\]\[clip0\]overlay=.*;\[v1\]\[clip1\]overlay=.*;\[v2\]drawtext=")
                still = build_still_command(spec, Span(0, 1, 30), Path("cover.png"), SIZES["4k"], parts)
                self.assertIn("[v1][clip1]overlay=", still[still.index("-filter_complex") + 1])
                sheet = build_stills_command(spec, [12, 75], Path("sheet"), parts)
                self.assertEqual([value for name, value in pairwise(sheet) if name == "-i"], files[:-1])
                self.assertIn("[v1][clip1]overlay=", sheet[sheet.index("-filter_complex") + 1])

    def test_every_text_line_becomes_its_own_filter(self) -> None:
        graph = build_filter_graph(film_spec(scenes=[scene(text="A\nB", size=80, y=800)]))
        self.assertIn("textfile=scene0_line0.txt", graph)
        self.assertIn("textfile=scene0_line1.txt", graph)
        self.assertIn(f"y={800 + round(80 * DEFAULT_LINE_HEIGHT)}", graph)

    def test_line_height_and_alignment_reach_every_line(self) -> None:
        text = scene(text="A\nB\nC", size=80, y=800, line_height=1.5)
        for align, left in (("left", "130"), ("center", "(w-text_w)/2"), ("right", "w-text_w-130")):
            with self.subTest(align=align):
                graph = build_filter_graph(film_spec(scenes=[text | {"align": align}]))
                self.assertEqual(
                    re.findall(r":x=([^:]*):y=(\d+)", graph), [(left, "800"), (left, "920"), (left, "1040")]
                )

    def test_every_text_of_a_scene_has_its_own_style_and_time(self) -> None:
        texts = [
            {"text": "A\nB", "size": 80, "y": 300, "color": "#2563EB", "fade_s": 0},
            {"text": "C", "size": 40, "y": 700, "start": 1.5, "font": "fonts/Bold.ttf", "align": "right"},
        ]
        graph = build_filter_graph(film_spec(scenes=[scene(), {"start": 1, "end": 3, "texts": texts}]))
        drawn = [part for part in graph.split(";") if "scene1_" in part]
        self.assertEqual(
            [re.findall(r"textfile=(\w+)", part)[0] for part in drawn], [f"scene1_line{n}" for n in range(3)]
        )
        for part in drawn[:2]:
            for option in ("fontfile=font0.ttf", "fontsize=80", "fontcolor=0x2563EB", "enable=gte(n\\,30)*lt(n\\,90)"):
                self.assertIn(option, part)
        for option in (
            "font1.ttf",
            "fontsize=40",
            "alpha=clip((t-1.5)/0.4",
            "enable=gte(n\\,45)*lt(n\\,90)",
            "x=w-text_w-130",
        ):
            self.assertIn(option, drawn[2])

    def test_text_is_drawn_without_expansion(self) -> None:
        graph = build_filter_graph(film_spec(scenes=[scene(text="Sale 50% off")]))
        self.assertIn("textfile=scene0_line0.txt:expansion=none:", graph)
        self.assertNotIn("50%", graph)

    def test_scene_font_is_used(self) -> None:
        graph = build_filter_graph(film_spec(scenes=[scene(font="fonts/Bold.ttf")]))
        self.assertIn("fontfile=font1.ttf", graph)

    def test_box_is_drawn_only_during_its_scene(self) -> None:
        box = {"x": 130, "y": 620, "w": 140, "h": 8, "color": "#2563EB"}
        graph = build_filter_graph(film_spec(scenes=[scene(start=1, end=3, boxes=[box])]))
        self.assertIn("drawbox=x=130:y=620:w=140:h=8:color=0x2563EB:t=fill:enable=gte(n\\,30)*lt(n\\,90)", graph)

    def test_large_boxes_count_as_work_for_the_time_left(self) -> None:
        box = {"x": 0, "y": 0, "w": 1080, "h": 1920, "color": "#2563EB"}
        boxes = [box, box | {"h": 960}]
        scenes = [scene(end=1), scene(start=1, end=2, boxes=[box]), scene(start=2, end=3, boxes=boxes)]
        spec = film_spec(duration_s=4, scenes=scenes)
        work = ffmpeg._work(spec, range(120))
        self.assertEqual([work[frames] for frames in (0, 30, 60, 90, 120)], [0, 30, 120, 240, 270])
        self.assertEqual(ffmpeg._work(spec, range(59, 62)), [0, 3, 7, 11])

    def test_every_frame_shows_exactly_one_of_the_scenes_that_touch(self) -> None:
        for cuts in ((0, 0.1, 0.7, 1.1, 1.5, 3), (0, 1 / 3, 2 / 3, 4 / 3, 11 / 3), (0, 0.333, 2.9999, 100 / 3, 177.7)):
            for fps in FRAME_RATES:
                with self.subTest(cuts=cuts, fps=fps):
                    scenes = [scene(start=start, end=end) for start, end in pairwise(cuts)]
                    graph = build_filter_graph(film_spec(duration_s=cuts[-1], fps=fps, scenes=scenes))
                    frames = round(cuts[-1] * fps)
                    expected = [
                        [index for index, (start, end) in enumerate(pairwise(cuts)) if start <= frame / fps < end]
                        for frame in range(frames)
                    ]
                    self.assertEqual(scenes_by_frame(graph, frames), expected)
                    self.assertEqual({len(shown) for shown in expected}, {1})

    def test_scene_edges_ignore_errors_of_computed_seconds(self) -> None:
        scenes = [scene(end=0.1 + 0.2), scene(start=0.1 + 0.2, end=1.1 + 2.2), scene(start=1.1 + 2.2, end=4)]
        shown = scenes_by_frame(build_filter_graph(film_spec(duration_s=4, scenes=scenes)), 120)
        self.assertEqual(shown, [[0]] * 9 + [[1]] * 90 + [[2]] * 21)

    def test_text_fades_in_only_when_the_fade_is_longer_than_a_frame(self) -> None:
        for fade, curve in ((0, None), (0.01, None), (1 / 30, None), (0.05, "alpha=clip((t-1.5)/0.05\\,0\\,1):")):
            with self.subTest(fade_s=fade):
                graph = build_filter_graph(film_spec(scenes=[scene(start=1.5, end=3, fade_s=fade)]))
                self.assertIn(curve or "drawtext", graph)
                self.assertEqual("alpha" in graph, curve is not None)

    def test_every_layer_is_drawn_in_rgb(self) -> None:
        graph = build_filter_graph(film_spec(logo="brand/logo.png", scenes=[scene(logo=LOGO)]))
        self.assertIn("color=c=0x0B0B0F:s=1080x1920:r=30:d=15,format=rgb24[v0]", graph)
        self.assertRegex(graph, r"overlay=[^;]*:format=rgb\[v1\]")
        self.assertIn("[v2]scale=1080:1920:out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=", graph)

    def test_logo_is_scaled_and_overlaid(self) -> None:
        graph = build_filter_graph(film_spec(logo="brand/logo.png", scenes=[scene(end=4, logo=LOGO)]))
        self.assertIn("[0:v]split=1[src0]", graph)
        self.assertIn("[src0]scale=400:-1,format=rgba[lg0]", graph)
        self.assertIn("overlay=x=340:y=560:enable=gte(n\\,0)*lt(n\\,120)", graph)

    def test_scene_logo_without_a_file_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "no logo file"):
            build_filter_graph(film_spec(scenes=[scene(logo=LOGO)]))


class SoundtrackTests(unittest.TestCase):
    def test_clips_are_mixed_with_the_own_audio_and_replace_the_tone(self) -> None:
        own, beep, mixed = (Track(Path(name), "anull") for name in ("song.mp3", "clip0.wav", "mix.wav"))
        audio = {"file": "song.mp3", "volume": 0.5}
        spoken = {"voice": audio, "music": audio}
        for changes, videos, expected, tracks in (
            ({}, [], None, None),
            ({"audio": audio}, [], own, None),
            ({}, [beep], mixed, [beep]),
            ({"audio": audio}, [beep], mixed, [own, beep]),
            (spoken, [], own, None),
            (spoken, [beep], mixed, [own, beep]),
        ):
            with (
                self.subTest(changes=changes, videos=len(videos)),
                mock.patch("reelskit.film.ffmpeg.film_sound", return_value=nullcontext(own if changes else None)),
                mock.patch("reelskit.film.clips.sound_tracks", return_value=videos),
                mock.patch("reelskit.film.ffmpeg.mix", return_value=mixed) as mix,
                ffmpeg.soundtrack(film_spec(**changes), Path(), []) as track,
            ):
                self.assertEqual(track, expected)
                self.assertEqual([call.args[0] for call in mix.call_args_list], [tracks] if tracks else [])


class CommandTests(unittest.TestCase):
    def test_encoding_settings_are_social_ready(self) -> None:
        command = " ".join(build_command(film_spec(), Path("out.mp4")))
        self.assertIn("-crf 16", command)
        self.assertIn("-pix_fmt yuv420p", command)

    def test_film_gets_no_metadata_of_its_clips(self) -> None:
        self.assertIn(("-map_metadata", "-1"), pairwise(build_command(film_spec(), Path("out.mp4"))))

    def test_layout_grows_with_the_output_size(self) -> None:
        box = {"x": 130, "y": 620, "w": 140, "h": 8, "color": "#2563EB"}
        spec = film_spec(scenes=[scene(size=90, y=800, boxes=[box])])
        command = " ".join(build_command(spec, Path("out.mp4"), SIZES["4k"], QUALITIES["master"]))
        for part in ("s=2160x3840", "drawbox=x=260:y=1240:w=280:h=16", "fontsize=180", "-crf 12", "-maxrate 68M"):
            self.assertIn(part, command)
        spec = film_spec(scenes=[scene(size=90, place="top", align="left")])
        self.assertIn(":x=260:y=576:", " ".join(build_command(spec, Path("out.mp4"), SIZES["4k"])))

    def test_span_is_cut_after_the_filters(self) -> None:
        command = build_command(film_spec(), Path("out.mp4"), span=Span(120, 240, 30))
        cut = command.index("-ss")
        self.assertEqual(command[cut : cut + 4], ["-ss", "4.000000", "-t", "4.000000"])
        self.assertGreater(cut, command.index("-filter_complex"))
        self.assertNotIn("-ss", build_command(film_spec(), Path("out.mp4")))

    def test_still_has_no_sound_and_no_video_compression(self) -> None:
        command = build_still_command(film_spec(), Span(75, 76, 30), Path("cover.png"), SIZES["4k"])
        joined = " ".join(command)
        for part in ("s=2160x3840", "format=rgb24[vout]", "-ss 2.500000 -frames:v 1"):
            self.assertIn(part, joined)
        for part in ("libx264", "aout", "yuv420p", "bt709"):
            self.assertNotIn(part, joined)

    def test_stills_are_chosen_by_number_after_the_last_layer(self) -> None:
        command = build_stills_command(film_spec(), [12, 75], Path("50% off"))
        graph = command[command.index("-filter_complex") + 1]
        self.assertTrue(graph.endswith(r"[v2]select=eq(n\,12)+eq(n\,75),format=rgb24[vout]"), graph)
        self.assertEqual(command[command.index("-frames:v") + 1], "2")
        self.assertEqual(command[-1], "50%% off/%06d.png")

    def test_logo_input_is_added_only_when_needed(self) -> None:
        self.assertNotIn("-loop", build_command(film_spec(), Path("out.mp4")))
        self.assertIn("-loop", build_command(film_spec(logo="brand/logo.png"), Path("out.mp4")))

    def test_picture_that_ffmpeg_cannot_read_stops_the_render(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            touch(root / "brand/a.png", b"not a picture")
            folder = touch(root / "inputs/logo").parent
            for code in (0, 1):
                failed = mock.patch("subprocess.run", return_value=CompletedProcess([], code))
                with self.subTest(code=code), failed, self.assertRaisesRegex(ValueError, "cannot read the logo a.png"):
                    ffmpeg._save_picture(root / "brand/a.png", folder / "logo.png", "logo")


class ProviderTests(unittest.TestCase):
    def test_known_provider_is_returned(self) -> None:
        self.assertEqual(get_provider("ffmpeg").name, "ffmpeg")

    def test_unknown_provider_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown provider 'missing'"):
            get_provider("missing")


if __name__ == "__main__":
    unittest.main()
