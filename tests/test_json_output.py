import argparse
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit import __version__, ci, doctor
from reelskit.cli import app, console, json_output
from reelskit.cli.app import main
from reelskit.integrations.events import Event, EventLog
from reelskit.project import workspace
from reelskit.sound.loudness import NoSoundTrackError
from reelskit.sound.meter import Moment, NoLoudnessError, SoundLevels
from support import scene, tiny_font, touch

REEL: dict[str, Any] = {
    "slug": "reel",
    "format": "9:16",
    "platform": "youtube",
    "fps": "auto",
    "resolution": "auto",
    "duration_s": 4,
    "elements": [],
}
FOREIGN_COMMAND = """
import os, subprocess, sys
from reelskit.cli import app

class Group:
    def register(commands):
        commands.add_parser("foreign").set_defaults(handler=handler)

def handler(_):
    print("a line of the command")
    subprocess.run([sys.executable, "-c", "print('a line of a program')"])
    os.write(1, b"a line of a library\\n")
    print("a line to the real stream", file=sys.__stdout__)
    return 0

app.COMMAND_GROUPS = (Group,)
sys.exit(app.main(sys.argv[1:]))
"""
LONG_COMMAND = """
import sys
from reelskit.cli import console, json_output

sys.exit(json_output.print_json(lambda: console.provide(text="a" * 10**6) or 3))
"""


class JsonTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        touch(Path("reel/page.html"))
        self.write("reel", REEL)
        self.write("motion", {"page": "reel/page.html", "duration": 4})

    def write(self, name: str, content: object) -> None:
        touch(Path(f"reel/data/{name}.json"), json.dumps(content).encode())

    def run_text(self, *arguments: str) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                code = main(list(arguments))
            except SystemExit as end:
                code = int(end.code or 0)
        return code, output.getvalue(), errors.getvalue()

    def run_json(self, *arguments: str, code: int = 0) -> dict[str, Any]:
        """Run a command and return its object, which must be the whole output."""
        found, output, errors = self.run_text(*arguments, "--json")
        content: dict[str, Any] = json.loads(output)
        self.assertEqual((found, errors), (code, ""), output)
        self.assertEqual(list(content), ["ok", "messages", "files", "data"])
        self.assertEqual(content["ok"], code == 0)
        return content


class OptionTests(JsonTestCase):
    def test_option_is_accepted_at_every_place(self) -> None:
        expected = self.run_text("check", "reel", "--json")
        self.assertEqual(json.loads(expected[1])["messages"][0]["code"], "project.valid")
        for arguments in (["--json", "check", "reel"], ["check", "--json", "reel"], ["check", "reel", "--js"]):
            with self.subTest(arguments):
                self.assertEqual(self.run_text(*arguments), expected)

    def test_option_with_a_value_is_an_error_in_json(self) -> None:
        for arguments in (["--json=true", "check", "reel"], ["check", "reel", "--js=1"]):
            with self.subTest(arguments):
                code, output, errors = self.run_text(*arguments)
                self.assertEqual((code, errors), (2, ""))
                (message,) = json.loads(output)["messages"]
                self.assertEqual((message["level"], message["code"]), ("fail", "argument.invalid"))
                self.assertIn("ignored explicit argument", message["text"])

    def test_name_after_two_dashes_is_not_an_option(self) -> None:
        code, output, errors = self.run_text("check", "--", "--json")
        self.assertEqual((code, output), (1, ""))
        self.assertIn("[FAIL] missing file: --json", errors)

    def test_output_without_the_option_is_text(self) -> None:
        EventLog(workspace.EVENTS).append(Event("render_started", "żółw"))
        for arguments, code, output, errors in (
            (["check", "reel"], 0, "[OK] configuration and margins are valid\n", ""),
            (["check", "none"], 1, "", f"[FAIL] missing file: {Path('none/data/reel.json')}\n"),
            (["version"], 0, f"reels {__version__}\n", ""),
        ):
            with self.subTest(arguments):
                self.assertEqual(self.run_text(*arguments), (code, output, errors))
        lines = self.run_text("events")[1].splitlines()
        self.assertEqual([json.loads(line)["project"] for line in lines], ["żółw", "reel"])
        self.assertTrue(self.run_text("recommend", "reel")[1].startswith("Setting  Recommended"))
        self.assertIn("usage: reels check [-h] [--json]", self.run_text("check", "--help")[1])

    def test_every_command_describes_the_option(self) -> None:
        for command in ("check", "render", "recommend", "loudness", "doctor", "captions", "events"):
            self.assertIn("--json", self.run_text(command, "--help")[1], command)

    def test_help_is_one_message(self) -> None:
        (message,) = self.run_json("check", "--help")["messages"]
        self.assertEqual((message["level"], message["code"]), ("note", "command.help"))
        self.assertIn("project_dir", message["text"])
        with mock.patch.dict("os.environ", FORCE_COLOR="1"):
            self.assertEqual(self.run_json("check", "--help")["messages"], [message])

    def test_exit_codes_are_the_same_as_for_text(self) -> None:
        self.write("film", [])
        for arguments in (
            ["check", "reel"],
            ["check", "none"],
            ["render", "none"],
            ["render", "reel", "--size", "8k"],
            ["loudness", "none.mp4"],
            ["loudness", "none.mp4", "--target", "loud"],
            ["recommend"],
            ["chekc", "reel"],
            [],
            ["--help"],
        ):
            with self.subTest(arguments):
                code = self.run_text(*arguments)[0]
                self.assertTrue(self.run_json(*arguments, code=code)["messages"])


class ForeignCommandTests(JsonTestCase):
    """A command that knows nothing about ``--json`` still gives a complete object."""

    def run_handler(self, handler: Callable[[], object], code: int = 0) -> dict[str, Any]:
        def register(commands: Any) -> None:
            def run(_: argparse.Namespace) -> object:
                return handler() or 0

            commands.add_parser("foreign").set_defaults(handler=run)

        with mock.patch.object(app, "COMMAND_GROUPS", (mock.Mock(register=register),)):
            return self.run_json("foreign", code=code)

    def test_printed_text_becomes_messages(self) -> None:
        def handler() -> None:
            print("saved stems: song.wav")
            print("[OK] rendered: out/żółw.mp4")
            print(console.table(("Name", "Size"), [("A", "1")]))
            print("\nNote: first.\n[WARN] second\n[--] tool: missing\n       Install: tool")
            console.success("saved the cover: cover.png")
            print("no line end", end="")

        content = self.run_handler(handler)
        self.assertEqual(
            [(message["level"], message["code"], message["text"]) for message in content["messages"]],
            [
                ("note", "file.saved", "saved stems: song.wav"),
                ("ok", "render.done", "rendered: out/żółw.mp4"),
                ("note", "output.table", "Name  Size\n----  ----\nA     1"),
                ("note", "other", "first."),
                ("warn", "other", "second"),
                ("note", "other", "tool: missing\nInstall: tool"),
                ("ok", "file.saved", "saved the cover: cover.png"),
                ("note", "other", "no line end"),
            ],
        )
        self.assertEqual(content["files"], ["out/żółw.mp4", "cover.png"])

    def test_values_files_and_text_are_added_by_the_console(self) -> None:
        size = doctor.Finding("tool", True, "found")

        def handler() -> None:
            console.show("a table", rows=(size,), file=Path("a.json"))
            console.show("a line without values")
            console.provide(silence=-float("inf"), length=1.5, count=2, missing=None, names={1: "żółw"})
            console.wrote(Path("a.json"))
            console.wrote(Path("a.json"))

        content = self.run_handler(handler)
        self.assertEqual([message["text"] for message in content["messages"]], ["a line without values"])
        self.assertEqual(content["files"], ["a.json"])
        rows = [{"name": "tool", "ok": True, "message": "found", "fix": "", "optional": False}]
        values = {"silence": None, "length": 1.5, "count": 2, "missing": None, "names": {"1": "żółw"}}
        self.assertEqual(content["data"], {"rows": rows, "file": "a.json"} | values)

    def test_values_of_a_part_stay_out_of_the_values_of_the_command(self) -> None:
        def handler() -> None:
            console.provide(size=1)
            with console.part() as first:
                console.provide(size=2, length=3)
                console.success("saved the cover: cover.png")
            with contextlib.suppress(RuntimeError), console.part():
                console.provide(size=4)
                raise RuntimeError
            console.provide(first=first)

        content = self.run_handler(handler)
        self.assertEqual(content["data"], {"size": 1, "first": {"size": 2, "length": 3}})
        self.assertEqual([message["text"] for message in content["messages"]], ["saved the cover: cover.png"])
        with console.part() as values:
            console.provide(size=1)
        self.assertEqual(values, {})

    def test_warnings_of_a_block_are_noted_and_still_shown(self) -> None:
        def handler() -> None:
            with console.noted_warnings() as noted:
                console.warning("first")
                with console.noted_warnings() as inner:
                    console.warning("second")
                console.success("done")
            console.warning("third")
            console.provide(noted=noted, inner=inner)

        content = self.run_handler(handler)
        self.assertEqual(content["data"], {"noted": ["first"], "inner": ["second"]})
        warnings = [message["text"] for message in content["messages"] if message["level"] == "warn"]
        self.assertEqual(warnings, ["first", "second", "third"])
        with contextlib.redirect_stderr(io.StringIO()) as errors, console.noted_warnings() as noted:
            console.warning("first")
        self.assertEqual((noted, errors.getvalue()), (["first"], "[WARN] first\n"))

    def test_values_of_one_part_do_not_mix_with_the_others(self) -> None:
        def handler() -> None:
            console.provide(price=1)
            parts = []
            for price in (49, 19):
                with contextlib.suppress(ValueError), console.part() as part:
                    parts.append(part)
                    console.provide(price=price)
                    raise ValueError("a failed film")
            console.provide(parts=parts)

        self.assertEqual(self.run_handler(handler)["data"], {"price": 1, "parts": [{"price": 49}, {"price": 19}]})
        with console.part() as part:
            console.provide(price=1)
        self.assertEqual(part, {})

    def test_every_way_to_end_gives_an_object(self) -> None:
        for handler, code, message in (
            (lambda: 1, 1, None),
            (lambda: sys.exit(3), 3, None),
            (lambda: sys.exit("wrong name"), 1, ("fail", "other", "wrong name")),
            (lambda: signal.raise_signal(signal.SIGINT), 130, ("warn", "command.stopped", "stopped by the user")),
        ):
            with self.subTest(code=code):
                messages = [tuple(found.values()) for found in self.run_handler(handler, code)["messages"]]
                self.assertEqual(messages, [message] if message else [])

    def test_unexpected_error_keeps_its_traceback(self) -> None:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = json_output.print_json(lambda: 1 // 0)
        message = json.loads(output.getvalue())["messages"][0]
        self.assertEqual((code, message["code"]), (1, "command.crashed"))
        self.assertIn("ZeroDivisionError", message["text"])
        self.assertIn("Traceback", errors.getvalue())
        self.assertIsNone(json_output.active())

    def test_programs_and_libraries_cannot_break_the_object(self) -> None:
        command = [sys.executable, "-c", FOREIGN_COMMAND, "foreign", "--json"]
        environment = os.environ | {"PYTHONUTF8": "1"}
        result = subprocess.run(command, env=environment, capture_output=True, encoding="utf-8", check=False)
        messages = json.loads(result.stdout)["messages"]
        self.assertEqual([message["text"] for message in messages], ["a line of the command"])
        lines = sorted(result.stderr.splitlines())
        self.assertEqual(lines, ["a line of a library", "a line of a program", "a line to the real stream"])

    def test_reader_can_close_the_pipe_early(self) -> None:
        reader, writer = os.pipe()
        process = subprocess.Popen([sys.executable, "-c", LONG_COMMAND], stdout=writer, stderr=subprocess.PIPE)
        os.close(writer)
        self.assertEqual(os.read(reader, 1), b"{")
        os.close(reader)
        errors = process.communicate(timeout=60)[1]
        self.assertEqual((process.returncode, errors), (3, b""))


class DataTests(JsonTestCase):
    def test_check_gives_the_settings_and_the_free_area(self) -> None:
        self.write("reel", REEL | {"elements": [{"name": "title", "x": 100, "width": 900}]})
        content = self.run_json("check", "reel", code=1)
        self.assertEqual([message["code"] for message in content["messages"]], ["margin.left", "margin.right"])
        data = content["data"]
        self.assertEqual((data["problems"], data["warnings"], data["project"]), (2, 0, "reel"))
        self.assertEqual(data["film_file"], str(Path("reel/data/motion.json")))
        self.assertEqual(data["reel"]["duration_s"], 4)
        self.assertEqual((data["safe_area"]["left"], data["safe_area"]["right"]), (130, 950))
        self.assertLess(data["safe_area"]["top"], data["safe_area"]["bottom"])

    def test_check_of_a_damaged_project_has_only_the_known_values(self) -> None:
        for content in (b"{", b"[]", '{"platform": "ż"}'.encode("cp1250")):
            touch(Path("reel/data/reel.json"), content)
            self.assertEqual(self.run_json("check", "reel", code=1)["data"]["reel"], {})
        self.write("reel", REEL | {"platform": ["youtube"]})
        self.assertIsNone(self.run_json("check", "reel", code=1)["data"]["safe_area"])

    def test_recommend_gives_numbers_and_reasons(self) -> None:
        data = self.run_json("recommend", "reel")["data"]
        advice = data["recommended"]
        self.assertEqual((advice["fps"], advice["size"], advice["width"], advice["height"]), (30, "1080p", 1080, 1920))
        self.assertIn("safe choice", advice["fps_reason"])
        self.assertTrue(advice["size_reason"])
        self.assertEqual((data["settings"]["fps"], data["settings"]["fps_source"]), (30, "recommended"))
        self.assertEqual(data["settings"]["ratio"], "9:16")
        wide = self.run_json("recommend", "reel", "--ratio", "16:9")["data"]
        self.assertEqual((wide["recommended"]["width"], wide["recommended"]["height"]), (1920, 1080))
        self.assertEqual((wide["settings"]["ratio"], wide["settings"]["size"]), ("16:9", "1080p"))

    def test_loudness_gives_the_measured_value_and_the_target(self) -> None:
        target = {"target_lufs": -14, "target_source": "your choice", "tolerance_lu": 1}
        for measured, code in ((-14.23, 0), (-9.5, 1)):
            levels = SoundLevels(measured, -3.4, None, (Moment(0, measured),))
            with self.subTest(measured=measured), mock.patch("reelskit.cli.loudness.measure", return_value=levels):
                content = self.run_json("loudness", "a.mp4", "--target", "-14", code=code)
                self.assertEqual(
                    content["data"],
                    {
                        "file": "a.mp4",
                        "loudness_lufs": measured,
                        **target,
                        "true_peak_db": -3.4,
                        "loudness_range_lu": None,
                        "moments": [{"start": 0, "lufs": measured}],
                    },
                )
                codes = [message["code"] for message in content["messages"]]
                self.assertEqual(codes, ["loudness.measured", "loudness.peak"])
        for error, message in (
            (NoSoundTrackError("the file has no sound track: a.mp4"), "loudness.no_sound"),
            (NoLoudnessError("the sound track is silent: a.mp4"), "loudness.silent"),
        ):
            with self.subTest(message), mock.patch("reelskit.cli.loudness.measure", side_effect=error):
                content = self.run_json("loudness", "a.mp4", "--target", "-14", code=1)
                self.assertEqual(content["data"], {"file": "a.mp4", "loudness_lufs": None, **target})
                self.assertEqual([found["code"] for found in content["messages"]], [message])

    def test_doctor_gives_every_check(self) -> None:
        findings = [doctor.Finding("ffmpeg", False, "not found", "install it"), doctor.Finding("python", True, "3.14")]
        with mock.patch.object(doctor, "examine", return_value=findings):
            content = self.run_json("doctor", code=1)
        self.assertEqual(
            [(check["name"], check["ok"]) for check in content["data"]["checks"]], [("ffmpeg", False), ("python", True)]
        )
        self.assertEqual(content["data"]["ready_engines"], [])
        self.assertEqual(content["messages"][0]["text"], "ffmpeg: not found\nFix: install it")

    def test_every_check_of_ci_is_one_message(self) -> None:
        error = "*** Error compiling 'a.py'...\n  File \"a.py\", line 1\n    def a(:\nSyntaxError: invalid syntax\n"
        results = [
            ci.CheckResult("compile", False, error),
            ci.CheckResult("projects", False, "reel: reel.json: format must be 9:16; reel: title: duplicate id"),
            ci.CheckResult("assets", True, "2 entries match the manifest"),
        ]
        touch(Path("src/reelskit/cli.py"))
        touch(Path(".agents/skills/demo/SKILL.md"))
        with mock.patch.object(ci, "run", return_value=results):
            messages = self.run_json("ci", code=1)["messages"]
            output = self.run_text("ci")[1]
        self.assertEqual(
            [(message["level"], message["code"], message["text"]) for message in messages],
            [
                ("fail", "ci.check", f"compile: {error.strip()}"),
                ("fail", "ci.check", f"projects: {results[1].message}"),
                ("ok", "assets.valid", "assets: 2 entries match the manifest"),
                ("fail", "ci.result", "CI: failed checks: compile, projects"),
            ],
        )
        self.assertTrue(output.startswith(f"[FAIL] compile: {error}\n[FAIL] projects: reel: "), output)

    def test_render_gives_its_settings_before_it_fails(self) -> None:
        touch(Path("main.ttf"), tiny_font("A"))
        Path("reel/data/motion.json").unlink()
        film = {"duration_s": 4, "fps": 25, "size": [1080, 1920], "background": "#000000", "font": "main.ttf"}
        self.write("film", film | {"scenes": [scene(size=90, y=900)]})
        with mock.patch("shutil.which", return_value=None):
            content = self.run_json("render", "reel", "--size", "720p", code=2)
        self.assertEqual(content["messages"][0]["code"], "provider.unavailable")
        settings = content["data"]["settings"]
        self.assertEqual((settings["fps"], settings["width"], settings["height"]), (25, 720, 1280))

    def test_every_mistake_in_the_settings_is_a_message_of_its_own(self) -> None:
        self.write("reel", REEL | {"platform": "vimeo", "fps": 31})
        for command, code in ((("check", "reel"), 1), (("render", "reel"), 2), (("cover", "reel", "--at", "1"), 2)):
            with self.subTest(command=command):
                messages = self.run_json(*command, code=code)["messages"]
                self.assertEqual({message["code"] for message in messages}, {"setting.fps", "name.unknown"})
                self.assertEqual(len(messages), 2)

    def test_other_commands_give_what_they_know(self) -> None:
        EventLog(workspace.EVENTS).append(Event("render_started", "żółw"))
        self.assertEqual(self.run_json("events")["data"]["events"][0]["project"], "żółw")
        self.assertEqual(self.run_json("version")["data"], {"version": __version__})
        self.assertEqual(self.run_json("profiles")["data"]["sizes"]["720p"]["width"], 720)
        touch(workspace.ASSETS / "brand" / "logo.png")
        content = self.run_json("assets", "scan")
        self.assertEqual(content["files"], [str(workspace.ASSETS / "manifest.json")])
        self.assertEqual(content["data"], {"entries": 1})
        touch(Path("a.srt"), b"1\n00:00:00,000 --> 00:00:02,000\nHi\n")
        content = self.run_json("captions", "reel", "a.srt")
        self.assertEqual(content["files"], [str(Path("reel/data/captions.json"))])
        self.assertEqual(content["data"], {"captions": 1})


if __name__ == "__main__":
    unittest.main()
