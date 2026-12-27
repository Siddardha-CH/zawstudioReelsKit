import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import safe_area
from reelskit.cli.app import main
from reelskit.delivery.profiles import PLATFORMS, VERTICAL, strictest
from reelskit.motion.camera import MotionError
from reelskit.motion.render import Inspection
from reelskit.motion.safe_area import Moment, TextBox
from reelskit.motion.spec import load_spec
from reelskit.project import workspace
from support import touch

PROJECT = workspace.PROJECTS / "reel"
OUTSIDE = [Moment(index / 10, (TextBox("/0", "Order today", 106, 270, 800, 600),)) for index in range(30)]
INSIDE = [Moment(index / 10, (TextBox("/0", "Order today", 130, 300, 800, 600),)) for index in range(30)]
MESSAGE = '"Order today" leaves the safe area by 24 px at 0 s: its left edge is at 106 px, the limit is 130 px'


class SafeAreaCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        self.look = self.enterContext(mock.patch("reelskit.cli.safe_area.look", return_value=INSIDE))
        survey = mock.patch("reelskit.cli.safe_area.survey", side_effect=lambda _, __, inspect: inspect(None))
        self.survey = self.enterContext(survey)

    def set_platform(self, name: str) -> None:
        path = PROJECT / "data" / "reel.json"
        config = json.loads(path.read_text(encoding="utf-8")) | {"platform": name}
        path.write_text(json.dumps(config), encoding="utf-8")

    def render(self, *options: str) -> int:
        def draw(*_: Any, inspect: Inspection[None] | None, **settings: Any) -> Path:
            if inspect is not None:
                inspect(mock.Mock())
            return touch(PROJECT / "out" / "reel.mp4")

        with (
            mock.patch("reelskit.motion.render.render", side_effect=draw),
            mock.patch("reelskit.cli.render.has_sound", return_value=False),
        ):
            return main(["render", str(PROJECT), "--skip-picture-check", *options])

    def test_check_without_the_option_needs_no_browser(self) -> None:
        self.assertEqual(main(["check", str(PROJECT)]), 0)
        self.survey.assert_not_called()

    def test_deep_check_confirms_a_good_film(self) -> None:
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 0)
        self.assertIn("\n[OK] no text stays outside the safe area for 0.5 s\n", self.output.getvalue())
        self.assertNotIn("Note: the film page", self.output.getvalue())
        self.assertTrue(self.output.getvalue().endswith("[OK] configuration and margins are valid\n"))

    def test_deep_check_fails_like_the_margins_of_a_text_film(self) -> None:
        self.look.return_value = OUTSIDE
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 1)
        self.assertEqual(self.errors.getvalue(), f"[FAIL] {MESSAGE}\n")

    def test_deep_check_uses_the_zones_of_the_platform(self) -> None:
        self.look.return_value = [Moment(index / 10, (TextBox("/0", "A", 130, 250, 9, 400),)) for index in range(30)]
        for name, code in (("all", 1), ("tiktok", 0)):
            with self.subTest(name):
                self.set_platform(name)
                self.assertEqual(main(["check", str(PROJECT), "--deep"]), code)

    def test_deep_check_names_what_the_page_may_use_only_once(self) -> None:
        Path("brand").mkdir()
        path = PROJECT / "data" / "motion.json"
        allowed = {"allow_network": ["https://example.com"], "allow_folders": ["brand"]}
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | allowed), encoding="utf-8")
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 0)
        warning = "[WARN] motion.json allows the film page to use https://example.com\n"
        self.assertEqual(self.errors.getvalue(), warning)
        self.assertEqual(self.output.getvalue().count("The film page may also read: brand\n"), 1)

    def test_wrong_files_are_reported_before_the_browser_starts(self) -> None:
        self.set_platform("cinema")
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 1)
        self.assertIn("[FAIL] reel.json: unknown platform 'cinema'", self.errors.getvalue())
        self.survey.assert_not_called()

    def test_project_without_an_animation_has_no_page_to_look_at(self) -> None:
        (PROJECT / "data" / "motion.json").unlink()
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 0)
        self.assertIn("this project has no motion.json", self.output.getvalue())
        self.survey.assert_not_called()

    def test_film_without_measurable_text_must_be_looked_at(self) -> None:
        self.look.return_value = [Moment(0, ()), Moment(0.1, ())]
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 0)
        self.assertIn("with `reels frames work/projects/reel --zones`", self.output.getvalue())
        self.assertNotIn("the safe area for", self.output.getvalue())

    def test_part_of_the_page_that_is_not_checked_is_named(self) -> None:
        unread = Moment(3, (), unread=True)
        note = (
            "Note: text in the iframe or the shadow root of the film page is not checked, look at it with `reels frames"
        )
        for moments, code in (([*INSIDE, unread], 0), ([*OUTSIDE, unread], 1), ([unread], 0)):
            with self.subTest(code=code, moments=len(moments)):
                self.look.return_value = moments
                self.assertEqual(main(["check", str(PROJECT), "--deep"]), code)
                self.assertEqual(self.output.getvalue().count(f"{note} work/projects/reel --zones`.\n"), 1)
                self.output.truncate(self.output.seek(0))

    def test_missing_browser_is_explained(self) -> None:
        self.survey.side_effect = MotionError("Chromium is not installed. Run: playwright install chromium")
        self.assertEqual(main(["check", str(PROJECT), "--deep"]), 2)
        self.assertIn("[FAIL] Chromium is not installed. Run: playwright", self.errors.getvalue())

    def test_render_warns_and_still_succeeds(self) -> None:
        self.look.return_value = OUTSIDE
        self.assertEqual(self.render(), 0)
        self.assertEqual(self.errors.getvalue(), f"[WARN] {MESSAGE}\n")
        self.assertIn("[OK] file size", self.output.getvalue())
        self.survey.assert_not_called()

    def test_one_look_names_the_platforms_whose_edges_a_text_crosses(self) -> None:
        self.look.return_value = [Moment(index / 10, (TextBox("/0", "A", 130, 250, 9, 400),)) for index in range(30)]
        platforms = [PLATFORMS[name] for name in ("tiktok", "instagram", "youtube")]
        safe_area.warn(load_spec(PROJECT / "data" / "motion.json"), platforms, mock.Mock())
        self.look.assert_called_once()
        zones = self.look.call_args.args[2]
        for platform in platforms:
            self.assertEqual(strictest([zones, platform.zones_for(VERTICAL)]), zones)
        first, second = self.errors.getvalue().splitlines()
        self.assertTrue(first.startswith('[WARN] for instagram: "A" leaves the safe area by 19 px at 0 s'), first)
        self.assertTrue(second.startswith('[WARN] for youtube: "A" leaves the safe area by 38 px at 0 s'), second)

    def test_render_without_the_check_is_still_a_good_render(self) -> None:
        self.look.side_effect = MotionError("the film page did not start")
        self.assertEqual(self.render(), 0)
        self.assertEqual(self.errors.getvalue(), "[WARN] the safe area was not checked: the film page did not start\n")

    def test_preview_is_not_checked(self) -> None:
        self.assertEqual(self.render("--from", "0", "--to", "1"), 0)
        self.look.assert_not_called()


if __name__ == "__main__":
    unittest.main()
