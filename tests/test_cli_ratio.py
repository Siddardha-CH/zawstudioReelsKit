import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.profiles import RATIOS, Size, Zones
from reelskit.motion.render import Inspection
from reelskit.motion.safe_area import Moment, TextBox
from reelskit.motion.spec import MotionSpec
from reelskit.project.config import default_config
from support import FONT, scene, tiny_font, touch

VALID = "configuration and margins are valid"
type Frame = tuple[float, float, float, float]


class RatioCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.project = Path("reel")
        touch(Path(FONT), tiny_font(" ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz", [500] * 53))
        self.write("reel", default_config("reel") | {"duration_s": 4, "fps": 30, "resolution": "1080p"})

    def write(self, name: str, content: object) -> None:
        touch(self.project / "data" / f"{name}.json", json.dumps(content).encode())

    def change(self, name: str, **values: Any) -> None:
        path = self.project / "data" / f"{name}.json"
        self.write(name, json.loads(path.read_text("utf-8")) | values)

    def write_film(self, *scenes: dict[str, Any]) -> None:
        base = {"duration_s": 4, "fps": 30, "size": [1080, 1920], "background": "#000000", "font": FONT}
        self.write("film", base | {"scenes": list(scenes) or [scene(end=4)]})

    def write_animation(self) -> None:
        touch(self.project / "film" / "index.html")
        self.write("motion", {"page": "reel/film/index.html", "duration": 4})

    def run_json(self, *arguments: str) -> dict[str, Any]:
        self.output.truncate(self.output.seek(0))
        main([*arguments, "--json"])
        content: dict[str, Any] = json.loads(self.output.getvalue())
        return content


class CheckTests(RatioCase):
    def test_check_looks_at_one_shape_or_at_all_of_them(self) -> None:
        self.write_film()
        for options, end in (
            ((), ""),
            (("--ratio", "4:5"), " for 4:5"),
            (("--ratio", "all"), " for 9:16, 4:5, 1:1, 16:9"),
        ):
            with self.subTest(options):
                self.output.truncate(self.output.seek(0))
                self.assertEqual(main(["check", "reel", *options]), 0, self.errors.getvalue())
                self.assertTrue(self.output.getvalue().endswith(f"[OK] {VALID}{end}\n"))

    def test_text_that_fits_only_one_shape_is_found(self) -> None:
        self.write_film(scene(end=4, text="A" * 26, size=100))
        self.assertEqual(main(["check", "reel", "--ratio", "16:9"]), 0, self.errors.getvalue())
        self.assertEqual(main(["check", "reel", "--ratio", "all"]), 1)
        self.assertEqual(self.errors.getvalue().count("scene 1: left edge at -123 px, minimum is 130 px"), 1)
        self.write_film(scene(end=4, text="\n".join("A" * 8), size=95, y=290))
        self.assertEqual(main(["check", "reel"]), 0)
        self.errors.truncate(self.errors.seek(0))
        self.assertEqual(main(["check", "reel", "--ratio", "all"]), 1)
        high = "film.json: scene 1: its texts and boxes are 912 px high together, but the apps leave only"
        self.assertEqual(
            self.errors.getvalue().splitlines(),
            [
                f"[FAIL] {name}: {high} {free} px uncovered, set their positions for {name} in ratios"
                for name, free in (("4:5", 833), ("1:1", 698), ("16:9", 820))
            ],
        )

    def test_own_shape_of_a_project_comes_first(self) -> None:
        self.write_film(scene(end=4, text="A" * 26, size=100))
        self.change("reel", format="16:9")
        self.assertEqual(main(["check", "reel"]), 0, self.errors.getvalue())
        self.assertEqual(main(["check", "reel", "--ratio", "all"]), 1)
        starts = [line.split(": ")[0] for line in self.errors.getvalue().splitlines()]
        self.assertEqual(starts, [f"[FAIL] {name}" for name in ("9:16", "4:5", "1:1") for _ in ("left", "right")])

    def test_only_the_own_shape_decides_the_status_in_the_list(self) -> None:
        self.write_film(scene(end=4, text="A" * 26, size=100))
        self.change("reel", format="16:9")
        with mock.patch("reelskit.cli.project.record_check") as record:
            main(["check", "reel", "--ratio", "1:1"])
            record.assert_not_called()
            main(["check", "reel", "--ratio", "all"])
            record.assert_called_once_with(self.project, [])

    def test_json_has_the_free_area_of_every_shape(self) -> None:
        self.write_film()
        data = self.run_json("check", "reel", "--ratio", "all")["data"]
        self.assertEqual(list(data["ratios"]), list(RATIOS))
        self.assertEqual(data["safe_area"], data["ratios"]["9:16"])
        self.assertEqual(data["ratios"]["16:9"], {"left": 130, "right": 1790, "top": 130, "bottom": 950})

    def test_damaged_project_gives_one_message(self) -> None:
        self.write_film()
        touch(self.project / "data" / "reel.json", b"{")
        content = self.run_json("check", "reel", "--ratio", "all")
        self.assertEqual([message["code"] for message in content["messages"]], ["json.syntax"])

    def test_unknown_shape_is_refused(self) -> None:
        self.write_film()
        with self.assertRaises(SystemExit) as end:
            main(["check", "reel", "--ratio", "3:4"])
        self.assertEqual(end.exception.code, 2)


class DeepCheckTests(RatioCase):
    def setUp(self) -> None:
        super().setUp()
        self.write_animation()
        self.places: dict[str, Frame | None] = {}
        look = mock.patch("reelskit.cli.safe_area.look", side_effect=self.look)
        self.enterContext(look)
        survey = mock.patch("reelskit.cli.safe_area.survey", side_effect=lambda _, __, inspect: inspect(None))
        self.survey = self.enterContext(survey)

    def look(self, spec: MotionSpec, _: object, zones: Zones) -> list[Moment]:
        inside = (130, 300, 900, 600)
        place = self.places.get(spec.ratio.name, inside)
        boxes = () if place is None else (TextBox("/0", "Order today", *place),)
        always = TextBox("/1", "Call us", *inside)
        return [Moment(index / 10, (*boxes, always)) for index in range(30)]

    def test_quick_check_names_the_shapes_that_nobody_looked_at(self) -> None:
        self.assertEqual(main(["check", "reel"]), 0, self.errors.getvalue())
        self.assertNotIn("Note", self.output.getvalue())
        self.assertEqual(main(["check", "reel", "--ratio", "all"]), 0)
        self.assertIn("the film page is not checked for 4:5, 1:1, 16:9, add --deep", self.output.getvalue())
        self.survey.assert_not_called()

    def test_every_shape_has_its_own_result(self) -> None:
        self.places = {"4:5": (130, 700, 900, 1000), "16:9": (900, 300, 1790, 600)}
        content = self.run_json("check", "reel", "--deep", "--ratio", "all")
        messages = {message["text"]: message["code"] for message in content["messages"]}
        failed = '4:5: "Order today" leaves the safe area by 37 px at 0 s: its bottom edge is at 1000 px'
        self.assertEqual(messages[f"{failed}, the limit is 963 px"], "text.outside")
        passed = "no text stays outside the safe area for 0.5 s"
        self.assertEqual(
            [text for text in messages if text.endswith(passed)], [passed, f"1:1: {passed}", f"16:9: {passed}"]
        )
        self.assertEqual(
            [(item["ratio"], item["side"]) for item in content["data"]["texts_outside"]], [("4:5", "bottom")]
        )

    def test_text_that_a_shape_loses_is_a_warning(self) -> None:
        self.places = {"1:1": None}
        self.assertEqual(main(["check", "reel", "--deep", "--ratio", "all"]), 0)
        self.assertEqual(self.errors.getvalue(), '[WARN] "Order today" is in the picture in 9:16 but not in 1:1\n')

    def test_advice_names_the_shape(self) -> None:
        with mock.patch("reelskit.cli.safe_area.look", return_value=[Moment(0, ())]):
            self.assertEqual(main(["check", "reel", "--deep", "--ratio", "1:1"]), 0)
        self.assertIn("with `reels frames reel --ratio 1:1 --zones`", self.output.getvalue())


class OutputTests(RatioCase):
    def draw(self, spec: Any, _: Path, out: Path, size: Size, *__: Any, **options: Any) -> Path:
        inspect: Inspection[None] | None = options.get("inspect")
        self.assertIsNone(inspect)
        self.drawn.append((spec.ratio.name, size.width, size.height))
        return touch(out)

    def render(self, *options: str) -> list[str]:
        self.drawn: list[tuple[str, int, int]] = []
        with (
            mock.patch("shutil.which", return_value="ffmpeg"),
            mock.patch("reelskit.film.ffmpeg.render", side_effect=self.draw),
            mock.patch("reelskit.cli.checks.require_renderable"),
        ):
            code = main(["render", "reel", "--skip-picture-check", "--skip-loudness", *options])
        self.assertEqual(code, 0, self.errors.getvalue())
        return sorted(path.name for path in (self.project / "out").glob("*.mp4"))

    def listed(self) -> dict[str, Any]:
        project: dict[str, Any] = self.run_json("list", "--projects-root", ".")["data"]["projects"][0]
        return project

    def test_film_of_another_shape_has_its_own_file(self) -> None:
        self.write_film()
        self.assertEqual(self.render(), ["reel.mp4"])
        self.assertEqual(self.drawn, [("9:16", 1080, 1920)])
        self.assertEqual(self.render("--ratio", "9:16"), ["reel.mp4"])
        self.assertEqual(self.render("--ratio", "4:5"), ["reel.4x5.mp4", "reel.mp4"])
        self.assertEqual(self.drawn, [("4:5", 1080, 1350)])
        self.assertIn("reel.16x9.preview.mp4", self.render("--ratio", "16:9", "--from", "1", "--to", "2"))
        self.assertEqual(self.render("--ratio", "16:9", "--size", "720p")[0], "reel.16x9.mp4")
        self.assertEqual(self.drawn, [("16:9", 1280, 720)])

    def test_own_shape_of_a_project_keeps_the_usual_name(self) -> None:
        self.write_film()
        self.change("reel", format="1:1")
        self.assertEqual(self.render(), ["reel.mp4"])
        self.assertEqual(self.drawn, [("1:1", 1080, 1080)])
        self.assertEqual(self.render("--ratio", "9:16"), ["reel.9x16.mp4", "reel.mp4"])

    def test_render_of_another_shape_does_not_change_the_list(self) -> None:
        self.write_film()
        self.render("--ratio", "1:1")
        self.assertIsNone(self.listed()["render"])
        self.render()
        self.assertEqual(self.listed()["render"]["result"], "finished")

    def test_review_needs_the_film_of_its_shape(self) -> None:
        touch(self.project / "out" / "reel.mp4")
        self.assertEqual(main(["review", "reel", "--ratio", "4:5"]), 2)
        self.assertIn("reel.4x5.mp4: run `reels render reel --ratio 4:5` first", self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
