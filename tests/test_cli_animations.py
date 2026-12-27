import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.motion.animations import AnimationReport, Animations
from reelskit.project import workspace
from support import touch

PROJECT = workspace.PROJECTS / "reel"
NOTE = "Note: these animations of the page follow the film time from the start of their scene: "
WARNING = "[WARN] a CSS transition does not play in a film, only its end is shown: "
ADVICE = ". Use tween() or @keyframes instead\n"


class AnimationReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        self.enterContext(mock.patch("shutil.which", return_value="ffmpeg"))
        self.enterContext(mock.patch("reelskit.cli.render.has_sound", return_value=False))
        self.output.truncate(self.output.seek(0))
        self.found = Animations()

    def draw(self, *_: Any, on_animations: AnimationReport, **__: Any) -> Path:
        on_animations(self.found)
        return touch(PROJECT / "out" / "reel.mp4")

    def run_command(self, name: str, *options: str) -> None:
        with mock.patch(f"reelskit.motion.render.{name}", side_effect=self.draw):
            self.assertEqual(main([*options, str(PROJECT)]), 0)

    def test_render_and_frames_name_the_animations_that_they_moved(self) -> None:
        self.found = Animations(frozenset({"spin", "drop"}), frozenset({"color"}))
        for name, *options in (("render", "render", "--skip-picture-check"), ("contact_sheet", "frames")):
            with self.subTest(command=options[0]):
                self.run_command(name, *options)
                self.assertEqual(self.output.getvalue().count(f"{NOTE}drop, spin.\n"), 1)
                self.assertEqual(self.errors.getvalue().count(f"{WARNING}color{ADVICE}"), 1)
            for stream in (self.output, self.errors):
                stream.truncate(stream.seek(0))

    def test_many_names_are_shortened(self) -> None:
        self.found = Animations(frozenset(f"move-{number}" for number in range(8)))
        self.run_command("contact_sheet", "frames")
        self.assertIn(f"{NOTE}move-0, move-1, move-2, move-3, move-4, 3 more.\n", self.output.getvalue())
        self.assertEqual(self.errors.getvalue(), "")

    def test_film_without_browser_animations_prints_nothing_about_them(self) -> None:
        self.run_command("contact_sheet", "frames")
        self.assertNotIn("Note:", self.output.getvalue())
        self.assertEqual(self.errors.getvalue(), "")

    def test_messages_have_codes_for_scripts(self) -> None:
        self.found = Animations(frozenset({"drop"}), frozenset({"color"}))
        with mock.patch("reelskit.motion.render.render", side_effect=self.draw):
            self.assertEqual(main(["render", str(PROJECT), "--skip-picture-check", "--json"]), 0)
        messages = [(message["level"], message["code"]) for message in json.loads(self.output.getvalue())["messages"]]
        self.assertEqual(messages[:2], [("note", "page.animations"), ("warn", "page.transitions")])


if __name__ == "__main__":
    unittest.main()
