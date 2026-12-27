import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.cli.params import options as repeating_options
from reelskit.delivery.footage import UnusableClipError
from reelskit.film.providers import FfmpegProvider
from reelskit.integrations.events import EventLog
from reelskit.project import workspace
from reelskit.project.params import Chosen
from support import scene, touch

PROJECT = workspace.PROJECTS / "reel"
OUT = PROJECT / "out"
PARAMS = {
    "name": {"type": "text", "default": "Jacket", "max_length": 12},
    "price": {"type": "number", "default": 39, "min": 0},
}
DEFAULTS = {"name": "Jacket", "price": 39}
FILM = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf", "fps": 30}
SCENES = [scene(end=4, text="{name}"), scene(end=4, y=1100, text="{price} EUR")]
COMMANDS = (["render"], ["cover", "--at", "1"], ["frames"], ["preview-image"], ["check", "--deep"])


class ParamsTestCase(unittest.TestCase):
    """Runs the real commands on a computer without ffmpeg and a browser. An engine only saves an empty file."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.object(shutil, "which", return_value=None))
        self.programs = self.enterContext(mock.patch("subprocess.Popen", side_effect=AssertionError("a program")))
        self.reels("init", "reel")
        path = PROJECT / "data" / "motion.json"
        self.film = json.loads(path.read_text(encoding="utf-8"))
        self.save(params=PARAMS)
        self.browser = self.enterContext(mock.patch.multiple("reelskit.motion.render", **self.engines()))

    def engines(self) -> dict[str, mock.Mock]:
        self.render = mock.Mock(side_effect=lambda _, __, out, *___, **____: touch(out))
        self.still = mock.Mock(side_effect=lambda _, __, ___, out, ____: touch(out))
        self.sheet = mock.Mock(side_effect=lambda _, __, ___, out, ____, **_____: touch(out))
        return {"render": self.render, "still": self.still, "contact_sheet": self.sheet}

    def save(self, **changes: Any) -> None:
        touch(PROJECT / "data" / "motion.json", json.dumps(self.film | changes).encode())

    def reels(self, *arguments: str, code: int = 0) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(main([*arguments]), code, output.getvalue())
        return output.getvalue()

    def run_film(self, command: str, *options: str, code: int = 0) -> str:
        return self.reels(command, str(PROJECT), *options, code=code)

    def draw(self, *options: str, code: int = 0) -> str:
        return self.run_film("render", "--skip-picture-check", "--skip-loudness", *options, code=code)

    def events(self) -> list[dict[str, Any]]:
        return EventLog(workspace.EVENTS).read()


class AnimatedFilmTests(ParamsTestCase):
    def test_two_versions_come_from_one_page(self) -> None:
        page = PROJECT / "film" / "index.html"
        before = page.read_bytes()
        output = self.draw("--set", "price=49", "--set", "name=Sale = -20%")
        self.assertIn('Values: name = "Sale = -20%", price = 49\n', output)
        self.assertIn('Values: name = "Jacket", price = 39\n', self.draw())
        specs, files = zip(*(call.args[0:3:2] for call in self.render.call_args_list), strict=True)
        self.assertEqual([spec.params for spec in specs], [{"name": "Sale = -20%", "price": 49}, DEFAULTS])
        self.assertRegex(files[0].name, r"^reel\.name-sale-20\.price-49\.[0-9a-f]{8}\.mp4$")
        self.assertEqual(files[1], OUT / "reel.mp4")
        self.assertEqual(page.read_bytes(), before)

    def test_wrong_values_stop_every_command_before_a_browser_or_a_program_starts(self) -> None:
        for command, *options in COMMANDS:
            with self.subTest(command):
                wrong = ("--set", "price=cheap", "--set", "name=A very long name", "--set", "prise=1")
                output = self.run_film(command, *options, *wrong, code=1 if command == "check" else 2)
                for problem in (
                    "--set price: must be a number such as 49 or 49.99, not 'cheap'",
                    "--set name: must have at most 12 characters, not 16",
                    "--set prise: there is no parameter 'prise', did you mean price?",
                ):
                    self.assertIn(problem, output)
        for engine in (self.render, self.still, self.sheet, self.programs):
            engine.assert_not_called()
        self.assertEqual(self.events(), [])

    def test_wrong_rules_stop_the_render_without_any_values(self) -> None:
        self.save(params={"price": {"type": "number", "default": "39"}})
        output = self.draw(code=2)
        self.assertIn("motion.json: params: price: default must be a number such as 49 or 49.99, not '39'", output)
        self.render.assert_not_called()

    def test_cover_and_sheet_of_other_values_do_not_replace_the_usual_ones(self) -> None:
        for command, engine, options in (("cover", self.still, ["--at", "1"]), ("frames", self.sheet, [])):
            with self.subTest(command), mock.patch("reelskit.delivery.stills.export", side_effect=lambda _, out: out):
                self.assertIn(f"{command}.price-4.5.png", self.run_film(command, *options, "--set", "price=4.5"))
                self.assertIn(f"{command}.png", self.run_film(command, *options))
                prices = [call.args[0].params["price"] for call in engine.call_args_list]
                self.assertEqual(prices, [4.5, 39])

    def test_preview_of_other_values_has_its_own_name(self) -> None:
        self.draw("--set", "price=49", "--from", "0", "--to", "1")
        self.assertEqual(self.render.call_args.args[2], OUT / "reel.price-49.preview.mp4")

    def test_preview_image_uses_the_finished_film_with_the_same_values(self) -> None:
        self.draw("--set", "price=49")
        image = "reelskit.cli.preview_image"
        with mock.patch(f"{image}.find_encoder"), mock.patch(f"{image}.probe", side_effect=UnusableClipError("empty")):
            output = self.run_film("preview-image", "--set", "price=49", code=2)
        self.assertIn(f"cannot read {OUT / 'reel.price-49.mp4'}: empty", output)

    def test_chosen_file_wins(self) -> None:
        output = self.run_film("cover", "--at", "1", "--set", "price=49", "--out", "none.txt", code=2)
        self.assertIn("price = 49", output)
        self.draw("--set", "price=49", "--out", "sale.mp4")
        self.assertEqual(self.render.call_args.args[2], Path("sale.mp4"))


class OptionTests(ParamsTestCase):
    def test_values_come_from_a_file_and_the_option_wins(self) -> None:
        touch(Path("offer.json"), '{"name": "Żółty płaszcz", "price": 49}'.encode())
        output = self.run_film("check", "--params", "offer.json", "--set", "name=Łoś")
        self.assertIn('Values: name = "Łoś", price = 49\n', output)
        output = self.run_film("check", "--params", "offer.json", code=1)
        self.assertIn("[FAIL] offer.json: name: must have at most 12 characters, not 13\n", output)

    def test_repeated_name_is_refused(self) -> None:
        for command, *options in COMMANDS:
            with self.subTest(command):
                values = ("price=1", "name=A", "price=2", "price=2")
                output = self.run_film(command, *options, *(f"--set={value}" for value in values), code=2)
                self.assertIn("[FAIL] --set price: given more than once, keep one\n", output)
        self.render.assert_not_called()

    def test_value_without_a_film_is_not_ignored(self) -> None:
        (PROJECT / "data" / "motion.json").unlink()
        self.run_film("check")
        output = self.run_film("check", "--set", "price=1", code=1)
        reason = "because the project has no motion.json or film.json yet"
        self.assertIn(f"[FAIL] --set price: there is no parameter 'price', {reason}\n", output)

    def test_options_that_repeat_a_film_keep_the_signs_of_a_shell(self) -> None:
        for text, written in (
            ("mug", "mug"),
            ("Summer sale", '"Summer sale"'),
            ("$5 off", "'$5 off'"),
            ('A\\B "C"', "'A\\B \"C\"'"),
            ("it's $5", """'it'"'"'s $5'"""),
        ):
            self.assertEqual(repeating_options(Chosen(changed={"name": text})), (f"--set name={written}",))

    def test_wrong_options_say_what_to_write(self) -> None:
        touch(Path("list.json"), b"[1]")
        for options, message in (
            (["--set", "price"], "argument --set: must be NAME=VALUE such as price=49, not 'price'"),
            (["--set", "=49"], "argument --set: must be NAME=VALUE such as price=49, not '=49'"),
            (["--params", "none.json"], "the file does not exist: none.json"),
            (["--params", "list.json"], "list.json: must hold a JSON object"),
        ):
            with self.subTest(options=options):
                content = json.loads(self.reels("--json", "render", str(PROJECT), *options, code=2))
                self.assertEqual([item["text"] for item in content["messages"]], [message])

    def test_json_has_the_values_and_the_code_of_a_wrong_one(self) -> None:
        content = json.loads(self.reels("--json", "check", str(PROJECT), "--set", "price=49"))
        self.assertEqual(content["data"]["params"], DEFAULTS | {"price": 49})
        content = json.loads(self.reels("--json", "check", str(PROJECT), "--set", "price=-1", code=1))
        self.assertEqual([message["code"] for message in content["messages"]], ["param.value"])

    def test_film_without_parameters_stays_as_it_was(self) -> None:
        self.save()
        self.assertNotIn("Values", self.draw())
        self.assertEqual((self.render.call_args.args[0].params, self.render.call_args.args[2]), ({}, OUT / "reel.mp4"))
        self.assertNotIn("params", json.loads(self.reels("--json", "check", str(PROJECT)))["data"])
        output = self.draw("--set", "price=49", code=2)
        self.assertIn("--set price: motion.json has no parameters, describe price in its params first", output)


class HistoryTests(ParamsTestCase):
    def test_log_holds_no_values_and_only_marks_a_film_with_other_ones(self) -> None:
        self.draw("--set", "name=Secret")
        self.draw("--set", "price=39")
        marks = [event["properties"].get("with_values") for event in self.events()]
        self.assertEqual(marks, [True, True, None, None])
        self.assertNotIn("secret", workspace.EVENTS.read_text(encoding="utf-8").lower())

    def test_check_with_values_does_not_count_as_the_check_of_the_project(self) -> None:
        self.run_film("check", "--set", "price=49")
        self.assertEqual(self.events(), [])
        self.run_film("check")
        self.assertEqual([event["event"] for event in self.events()], ["check_passed"])


class TextFilmTests(ParamsTestCase):
    def setUp(self) -> None:
        super().setUp()
        (PROJECT / "data" / "motion.json").unlink()
        touch(Path("Main.ttf"))
        self.write(params=PARAMS, scenes=SCENES)
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        draw = mock.patch.object(FfmpegProvider, "render", side_effect=lambda _, __, out, *___, **____: touch(out))
        self.provider = self.enterContext(draw)

    def write(self, **changes: Any) -> None:
        touch(PROJECT / "data" / "film.json", json.dumps(FILM | changes).encode())

    def test_values_are_in_the_scene_texts(self) -> None:
        self.draw("--set", "price=49.90")
        spec, _, out = self.provider.call_args.args[:3]
        self.assertEqual([item.text for item in spec.scenes], ["Jacket", "49.9 EUR"])
        self.assertEqual(out, OUT / "reel.price-49.9.mp4")

    def test_wrong_value_stops_before_the_engine(self) -> None:
        for command, *options in COMMANDS:
            with self.subTest(command):
                code = 1 if command == "check" else 2
                self.assertIn("--set price: must be", self.run_film(command, *options, "--set", "price=x", code=code))
        self.provider.assert_not_called()

    def test_value_too_wide_for_the_frame_stops_before_the_engine(self) -> None:
        self.write(
            params={"name": {"type": "text", "default": "Jacket"}}, scenes=[scene(end=4, size=90, text="{name}")]
        )
        self.assertIn("scene 1: right edge", self.draw("--set", f"name={'M' * 30}", code=2))
        self.provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
