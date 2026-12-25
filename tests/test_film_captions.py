import contextlib
import json
import re
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit.delivery.profiles import QUALITIES, SIZES, Size
from reelskit.delivery.timing import Span
from reelskit.film import ffmpeg
from reelskit.film.captions import with_captions
from reelskit.film.clips import Part, Source
from reelskit.film.spec import Clip, FilmSpec
from reelskit.film.validation import overlapping_texts
from reelskit.project.captions import Caption, Word, save
from reelskit.project.config import check_project, warnings
from reelskit.schema import SpecError
from support import FONT, film_spec, scene, tiny_font, touch

FILE = "reel/data/captions.json"
TWO = (Caption(0.5, 1.9, "First words\nof the voice"), Caption(2, 3.05, "Second"))
DRAWN = re.compile(r"\[v\d+\](draw\w+)=([^;]*):enable=gte\(n\\,(\d+)\)\*lt\(n\\,(\d+)\)\[v\d+\]")


class CaptionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(self.root))
        touch(self.root / FONT, tiny_font("abcdefghijklmnopqrstuvwxyzABCFS 0123456789"))
        touch(self.root / FILE)

    def film(self, captions: Sequence[Caption] = TWO, **style: Any) -> FilmSpec:
        save(self.root / FILE, list(captions))
        return film_spec(duration_s=60, scenes=[scene(end=60)], captions={"file": FILE} | style)

    def layers(self, spec: FilmSpec, size: Size = SIZES["1080p"]) -> list[tuple[str, dict[str, str], range]]:
        """Return the kind, the options and the frames of every layer, from the lowest to the highest."""
        command = ffmpeg.build_command(with_captions(spec, self.root), Path("out.mp4"), size)
        graph = command[command.index("-filter_complex") + 1]
        return [
            (kind, dict(option.split("=", 1) for option in options.split(":")), range(int(first), int(after)))
            for kind, options, first, after in DRAWN.findall(graph)
        ]


class DrawingTests(CaptionTestCase):
    def test_captions_are_the_highest_layers_in_their_own_frames(self) -> None:
        shown = [(options["textfile"], frames) for _, options, frames in self.layers(self.film())]
        first, second = range(15, 57), range(60, 92)
        self.assertEqual(
            shown,
            [
                ("scene0_line0.txt", range(1800)),
                ("scene1_line0.txt", first),
                ("scene1_line1.txt", first),
                ("scene2_line0.txt", second),
            ],
        )

    def test_captions_are_drawn_over_clips_and_several_texts(self) -> None:
        clip = Clip("clip.mp4")
        texts = {"start": 0, "end": 2, "texts": [{"text": "A", "y": 300}, {"text": "B", "y": 500}]}
        scenes = [texts | {"clip": {"file": clip.file}}, {"start": 2, "end": 4, "clip": {"file": clip.file}}]
        self.film()
        spec = with_captions(film_spec(scenes=scenes, captions={"file": FILE}), self.root)
        source = Source(Path(clip.file), (1080, 1920), 9)
        parts = [Part(clip, source, item.frames(30)) for item in spec.scenes if item.clip]
        layers = re.findall(
            r"\[v\d+\](?:\[(clip\d)\]overlay|drawtext)=([^;]*)", ffmpeg.build_filter_graph(spec, parts=parts)
        )
        drawn = [clip or re.findall(r"scene\d_line\d", options)[0] for clip, options in layers]
        texts_and_captions = ["scene0_line0", "scene0_line1", "scene2_line0", "scene2_line1", "scene3_line0"]
        self.assertEqual(drawn, ["clip0", "clip1", *texts_and_captions])

    def test_lines_stand_on_a_baseline_below_each_other(self) -> None:
        _, first, second, single = (options for _, options, _ in self.layers(self.film(size=50, y=1000)))
        self.assertEqual([line["y"] for line in (first, second, single)], ["1048", "1108", "1048"])
        self.assertEqual({line["y_align"] for line in (first, second, single)}, {"baseline"})

    def test_boxes_are_drawn_below_every_line_of_their_caption(self) -> None:
        layers = [options for _, options, _ in self.layers(self.film(size=100, y=1000, box_color="#112233"))]
        boxes, texts = layers[1:3], layers[3:5]
        self.assertEqual([box["y"] for box in boxes], ["1000", "1120"])
        for box in boxes:
            self.assertEqual((box["box"], box["boxh"], box["boxborderw"]), ("1", "120", "15|35"))
            self.assertEqual({box["boxcolor"], box["fontcolor"]}, {"#112233"})
        self.assertEqual([text["textfile"] for text in texts], [box["textfile"] for box in boxes])
        self.assertEqual([("box" in text, text["fontcolor"]) for text in texts], [(False, "#FFFFFF")] * 2)

    def test_captions_grow_with_the_output_size(self) -> None:
        for size, factor in (("720p", 2 / 3), ("4k", 2)):
            with self.subTest(size=size):
                *_, caption = (options for _, options, _ in self.layers(self.film(size=60, y=1200), SIZES[size]))
                self.assertEqual((caption["fontsize"], caption["y"]), (f"{60 * factor:g}", f"{1257 * factor:g}"))

    def test_own_font_is_copied_for_the_render(self) -> None:
        spec = self.film(font="fonts/Bold.ttf")
        self.assertEqual(spec.fonts, {FONT: "font0.ttf", "fonts/Bold.ttf": "font1.ttf"})
        self.assertEqual([options["fontfile"] for _, options, _ in self.layers(spec)][:2], ["font0.ttf", "font1.ttf"])

    def test_empty_lines_and_spaces_around_a_line_are_not_drawn(self) -> None:
        *_, caption = with_captions(self.film([Caption(0, 1, " one \n\n  two")]), self.root).scenes
        self.assertEqual(caption.lines, ["one", "two"])

    def test_word_times_do_not_change_the_picture(self) -> None:
        plain = Caption(0, 2, "First words")
        timed = Caption(0, 2, plain.text, (Word("First", 0), Word("words", 1.25)))
        self.assertEqual(self.layers(self.film([timed])), self.layers(self.film([plain])))

    def test_film_without_captions_stays_the_same(self) -> None:
        spec = film_spec()
        self.assertIs(with_captions(spec, self.root), spec)


class LongGraphTests(CaptionTestCase):
    def run_ffmpeg(self, spec: FilmSpec) -> tuple[list[list[str]], list[str]]:
        """Return the commands of a render and of a cover, and the filter graphs that ffmpeg would read."""
        commands: list[list[str]] = []
        graphs: list[str] = []

        def run(command: list[str], cwd: Path, **_: object) -> CompletedProcess[str]:
            file = cwd / ffmpeg.GRAPH_FILE
            commands.append(command)
            graphs.append(file.read_text(encoding="utf-8") if file.is_file() else "")
            touch(Path(command[-1]))
            return CompletedProcess(command, 0, "", "")

        with mock.patch("subprocess.run", run), mock.patch("shutil.which", return_value="ffmpeg"):
            ffmpeg.render(spec, self.root, self.root / "film.mp4", SIZES["720p"], QUALITIES["draft"])
            ffmpeg.still(spec, self.root, Span(30, 31, 30), self.root / "cover.png", SIZES["720p"])
        return commands, graphs

    def test_graph_of_many_captions_is_read_from_a_file(self) -> None:
        many = [Caption(index / 4, index / 4 + 0.2, f"Caption {index}\nsecond line") for index in range(150)]
        with mock.patch.object(ffmpeg, "MAX_GRAPH_LENGTH", 30_000):
            commands, graphs = self.run_ffmpeg(self.film(many, box_color="#000000"))
        for command, graph in zip(commands, graphs, strict=True):
            with self.subTest(output=Path(command[-1]).name):
                self.assertLess(len(" ".join(command)), 32_767)
                self.assertEqual(command[command.index("-/filter_complex") + 1], ffmpeg.GRAPH_FILE)
                self.assertNotIn("-filter_complex", command)
                self.assertEqual(graph.count("drawtext="), 1 + 150 * 4)
                self.assertTrue(graph.startswith("color=c=") and "[vout]" in graph)

    def test_short_graph_stays_in_the_command(self) -> None:
        commands, graphs = self.run_ffmpeg(self.film())
        self.assertEqual(graphs, ["", ""])
        for command in commands:
            self.assertEqual(command[command.index("-filter_complex") + 1].count("drawtext="), 4)


class CheckTests(CaptionTestCase):
    def check(self, captions: Sequence[Caption] = TWO, platform: str = "all", **style: Any) -> list[str]:
        """Check a project whose captions are saved in ``FILE``, unless the style names another file."""
        save(self.root / FILE, list(captions))
        return self.check_style(platform, **style)

    def check_style(self, platform: str = "all", **style: Any) -> list[str]:
        film = {"duration_s": 60, "size": [1080, 1920], "background": "#000000", "font": FONT}
        film |= {"scenes": [scene(end=60)], "captions": {"file": FILE} | style}
        reel = {"slug": "reel", "format": "9:16", "resolution": "auto", "fps": "auto", "duration_s": 60}
        for name, content in (("film.json", film), ("reel.json", reel | {"elements": [], "platform": platform})):
            touch(self.root / "reel/data" / name, json.dumps(content).encode())
        return check_project(Path("reel"))

    def test_captions_in_the_safe_area_are_right(self) -> None:
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check([Caption(0, 9, "x" * 26 + "\n" + "x" * 26)]), [])
        self.assertEqual(self.check([Caption(0, 9, "x" * 24 + "\n" + "x" * 24)], box_color="#000000"), [])

    def test_caption_wider_than_the_safe_area_is_named(self) -> None:
        for count, style in ((27, {}), (25, {"box_color": "#000000"}), (48, {"size": 31})):
            with self.subTest(count=count, style=style):
                (problem,) = self.check([*TWO, Caption(4, 9, "one two " + "x" * (count - 8))], **style)
                self.assertRegex(problem, r"^film\.json: caption 3 'one two x+(\.\.\.)?': left edge at [\d.]+ px")
                self.assertIn("minimum is 130 px, put a line break in its text or use a smaller size", problem)

    def test_width_is_measured_with_the_font_of_the_captions(self) -> None:
        for name, wide in ((FONT, 1000), ("fonts/Narrow.ttf", 100)):
            touch(self.root / name, tiny_font("ABCFSW", (500, *[wide] * 6)))
        fitting, long = ([Caption(0, 9, "W" * count)] for count in (14, 15))
        self.assertEqual(self.check(fitting), [])
        self.assertIn("left edge at 111.6 px", self.check(long)[0])
        self.assertIn("left edge at 120.16 px", self.check(fitting, box_color="#000000")[0])
        self.assertEqual(self.check(long, font="fonts/Narrow.ttf", box_color="#000000"), [])

    def test_captions_that_cover_a_text_share_one_warning(self) -> None:
        lines = [Caption(second, second + 1, f"Line {second}") for second in range(4)]
        self.assertEqual(overlapping_texts(self.film(lines), self.root), [])
        advice = "change y of the text or of the captions"
        for style, captions, named in (
            ({"y": 900}, lines, "caption 1 'Line 0' and 3 more: the texts overlap from 0 to 4 s"),
            ({"y": 900}, lines[2:3], "caption 1 'Line 2': the texts overlap from 2 to 3 s"),
        ):
            with self.subTest(named=named):
                notes = overlapping_texts(self.film(captions, **style), self.root)
                self.assertEqual(notes, [f"scene 1 and {named}, {advice}"])
        broken = [Caption(3, 2, "Backwards"), Caption(4, 5, " ")]
        self.assertEqual(overlapping_texts(self.film(broken, y=900), self.root), [])

    def test_long_caption_is_named_by_its_first_words(self) -> None:
        (problem,) = self.check([Caption(0, 9, "A voice that\nsays much more than fits in one line")])
        self.assertIn("caption 1 'A voice that says much more th...':", problem)

    def test_captions_under_the_interface_share_one_message_for_each_height(self) -> None:
        captions = [
            Caption(second, second + 1, text) for second, text in enumerate(("a\nb\nc", "one", "d\ne\nf", "g\nh\ni"))
        ]
        advice = "change y or size of the captions"
        for platform, y, expected in (
            ("all", 1100, "'a b c' and 2 more: bottom edge at 1302 px, the apps cover everything below 1248 px"),
            ("tiktok", 1100, "'a b c' and 2 more: bottom edge at 1302 px, tiktok covers everything below 1260 px"),
        ):
            with self.subTest(platform=platform, y=y):
                self.assertEqual(self.check(captions, platform, y=y), [f"film.json: caption 1 {expected}, {advice}"])
        above = "top edge at 200 px, the apps cover everything above 288 px"
        self.assertEqual(
            self.check(captions, y=200),
            [
                f"film.json: caption 1 'a b c' and 2 more: {above}, {advice}",
                f"film.json: caption 2 'one': {above}, {advice}",
            ],
        )

    def test_padding_of_the_box_counts_as_covered(self) -> None:
        self.assertEqual(self.check([TWO[1]], y=1181), [])
        self.assertIn("bottom edge at 1256 px", self.check([TWO[1]], y=1181, box_color="#000000")[0])

    def test_caption_must_stay_in_the_frame(self) -> None:
        self.assertIn(
            "film.json: captions: y is 1900, it must be from 0 to 1786 px to keep caption 1 'First words of the voice' "
            "in the frame",
            self.check(y=1900),
        )
        self.assertIn("y is 5, it must be from 8 to 1778 px", self.check(y=5, box_color="#000000")[0])
        self.assertIn("caption 1 'a a a a", self.check([Caption(0, 9, "a\n" * 40)])[0])
        self.assertIn("is 2688 px high, more than the frame", self.check([Caption(0, 9, "a\n" * 40)])[0])

    def test_style_is_checked(self) -> None:
        self.assertEqual(self.check(size=8), ["film.json: captions: size is 8, it must be from 16 to 1464 px"])
        self.assertEqual(self.check(color="red"), ["film.json: captions: invalid color: red"])
        self.assertEqual(self.check(box_color="red"), ["film.json: captions: invalid box_color: red"])
        (problem,) = self.check(colour="#000000")
        self.assertEqual(problem, "film.json: captions: unknown field colour, did you mean color?")

    def test_missing_file_is_explained(self) -> None:
        touch(self.root / "voice.srt")
        for file in ("reel/data/other.json", "voice.srt", "reel"):
            with self.subTest(file=file):
                (problem,) = self.check(file=file)
                self.assertTrue(problem.startswith(f"film.json: missing captions file: {file} (give the path"), problem)

    def test_mistakes_in_the_file_are_reported_once(self) -> None:
        late = "film.json: captions.json: caption 1 (0:59.000 to 1:01.000): ends after the film, which lasts 1:00.000"
        self.assertEqual(self.check([Caption(59, 61, "late")]), [late])
        self.assertIn("overlaps caption 1", "".join(self.check([Caption(0, 2, "one"), Caption(1, 3, "two")])))
        self.assertIn("has no text", "".join(self.check([Caption(0, 2, " ")])))
        self.assertIn("words must hold every", "".join(self.check([Caption(0, 2, "one two", (Word("one", 0),))])))
        self.assertIn("the word 'one' must start", "".join(self.check([Caption(0, 2, "one", (Word("one", 2),))])))
        self.assertEqual(self.check([]), ["film.json: captions.json: the file has no captions"])
        touch(self.root / FILE, b'{"captions": [{"start": 0, "text": "x"}]}')
        self.assertEqual(self.check_style(), ["film.json: captions.json: captions item 1: missing fields: end"])

    def test_characters_are_compared_with_the_font_of_the_captions(self) -> None:
        touch(self.root / "fonts/Polish.ttf", tiny_font("jaźń"))
        words = [Caption(0, 9, "jaźń")]
        missing = "film.json: captions: characters missing in {}, first in caption 1 (0:00.000 to 0:09.000)"
        self.assertTrue(self.check(words)[0].startswith(missing.format(FONT)))
        self.assertEqual(self.check(words, font="fonts/Polish.ttf"), [])
        self.assertEqual(warnings(Path("reel")), [])
        self.assertTrue(self.check(TWO, font="fonts/Polish.ttf")[0].startswith(missing.format("fonts/Polish.ttf")[:60]))

    def test_font_that_cannot_be_checked_is_only_a_warning(self) -> None:
        touch(self.root / "fonts/Old.pfb", b"%!PS-AdobeFont-1.0")
        self.assertEqual(self.check(font="fonts/Old.pfb"), [])
        self.assertIn("characters were not checked", "".join(warnings(Path("reel"))))
        self.assertEqual(
            self.check(font="fonts/No.ttf"),
            ["film.json: missing font file: fonts/No.ttf (put it in work/assets/fonts)"],
        )

    def test_reading_speed_is_checked_in_the_file_that_the_film_shows(self) -> None:
        save(self.root / "voice.json", [Caption(0, 0.5, "too many words to read")])
        self.assertEqual(self.check(file="voice.json"), [])
        self.assertIn("voice.json: caption 1 (0:00.000 to 0:00.500): 22 characters in 0.5 s", warnings(Path("reel"))[0])

    def test_wrong_platform_has_only_its_own_message(self) -> None:
        (problem,) = self.check(platform="myspace", y=1300)
        self.assertIn("unknown platform 'myspace'", problem)

    def test_captions_need_a_file(self) -> None:
        with self.assertRaisesRegex(SpecError, "captions: missing fields: file"):
            film_spec(captions={"size": 40})

    def test_film_with_a_composition_shows_its_own_captions(self) -> None:
        touch(self.root / "film/index.html")
        film = {"duration_s": 5, "composition": "film/index.html", "captions": {"file": FILE, "y": 1500}}
        self.check()
        touch(self.root / "reel/data/film.json", json.dumps(film).encode())
        self.assertEqual(
            check_project(Path("reel")),
            ["film.json: captions: not used with a composition, put them in its HTML file"],
        )


if __name__ == "__main__":
    unittest.main()
