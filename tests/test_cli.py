import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit import doctor
from reelskit.cli import console
from reelskit.cli.app import main
from reelskit.cli.codes import identify
from reelskit.cli.render import _report_steady
from reelskit.delivery.loop import Loop
from reelskit.delivery.picture_check import Part, allowed_parts
from reelskit.delivery.profiles import PLATFORMS, VERTICAL
from reelskit.delivery.timing import Span
from reelskit.film.providers import FfmpegProvider
from reelskit.film.stabilize import Plan
from reelskit.integrations.events import Event, EventLog
from reelskit.motion.render import LengthReport
from reelskit.project import workspace
from reelskit.sound.loudness import NoSoundTrackError
from reelskit.sound.meter import Moment, NoLoudnessError, SoundLevels
from support import scene, tiny_font, touch


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_init_builds_the_private_workspace(self) -> None:
        self.assertEqual(main(["init", "test-reel"]), 0)
        self.assertEqual([path.name for path in Path().iterdir()], ["work"])
        self.assertTrue((workspace.PROJECTS / "test-reel" / "video").is_dir())
        self.assertTrue((workspace.ASSETS / "fonts").is_dir())
        self.assertEqual(main(["check", str(workspace.PROJECTS / "test-reel")]), 0)

    def test_init_accepts_another_projects_folder(self) -> None:
        self.assertEqual(main(["init", "test-reel", "--projects-root", "elsewhere"]), 0)
        self.assertEqual([path.name for path in Path().iterdir()], ["elsewhere"])

    def init_steps(self, *options: str, packages: bool = True) -> list[str]:
        """Create a project and return the steps that the message names, without their numbers."""
        finding = doctor.Finding("packages", packages, "")
        with mock.patch.object(doctor, "check_packages", return_value=finding):
            self.assertEqual(main(["init", "reel", *options]), 0)
        lines = self.output.getvalue().partition("Next steps:\n")[2].splitlines()
        return [line.removeprefix(f"  {number}. ") for number, line in enumerate(lines, 1)]

    def test_init_names_the_steps_to_a_film(self) -> None:
        self.assertEqual(
            self.init_steps(),
            [
                "run `reels render work/projects/reel`",
                "fill in brief.md and change the animation in film/",
                "run `reels check work/projects/reel` before the next render",
            ],
        )

    def test_init_starts_with_the_doctor_without_the_motion_packages(self) -> None:
        steps = self.init_steps("--projects-root", "my films", packages=False)
        self.assertIn("run `reels doctor`", steps[0])
        self.assertEqual(steps[1], 'run `reels render "my films/reel"`')

    def test_init_outside_the_current_folder_says_where_to_run_reels(self) -> None:
        Path("here").mkdir()
        with contextlib.chdir("here"):
            steps = self.init_steps("--projects-root", "../there")
        folder = steps[0].removeprefix("open a terminal in ").partition(", because")[0]
        self.assertEqual(steps[1], "run `reels render reel`")
        with contextlib.chdir(folder):
            self.assertEqual(main(["check", "reel"]), 0)

    def test_check_warns_and_passes_without_a_film_file(self) -> None:
        self.init_steps()
        (workspace.PROJECTS / "reel" / "data" / "motion.json").unlink()
        self.assertEqual(main(["check", str(workspace.PROJECTS / "reel")]), 0)
        self.assertIn("[WARN] no film to render yet", self.output.getvalue() + self.errors.getvalue())

    def test_check_fails_for_a_missing_project(self) -> None:
        self.assertEqual(main(["check", "missing"]), 1)
        self.assertIn("[FAIL] missing file", self.errors.getvalue())

    def test_render_explains_a_missing_spec(self) -> None:
        self.assertEqual(main(["render", "missing"]), 2)
        self.assertIn("no motion.json or film.json", self.errors.getvalue())

    def test_check_and_render_name_the_same_wrong_field(self) -> None:
        main(["init", "reel"])
        project = workspace.PROJECTS / "reel"
        for field, value in (("duration", "10"), ("duration", None), ("fps", [30]), ("fps", "abc"), ("fps", None)):
            with self.subTest(field=field, value=value):
                content = {"page": "a.html", "duration": 1, field: value}
                (project / "data" / "motion.json").write_text(json.dumps(content), encoding="utf-8")
                for command, code in (("check", 1), ("render", 2)):
                    self.errors.seek(0)
                    self.errors.truncate()
                    self.assertEqual(main([command, str(project)]), code)
                    self.assertRegex(self.errors.getvalue(), rf"motion\.json: {field} must be a (whole )?number")

    def test_review_sheet_refuses_moments_outside_the_film(self) -> None:
        touch(Path("reel/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        for value in ("99", "4", "-1", "nan"):
            with self.subTest(value=value):
                self.assertEqual(main(["frames", "reel", "--at", "1", value]), 2)
        self.assertEqual(self.errors.getvalue().count("outside the film, choose a moment from 0 to less than 4 s"), 4)

    def test_render_cover_and_frames_refuse_the_same_projects(self) -> None:
        page = touch(Path("reel/page.html")).as_posix()
        good = {"page": page, "duration": 4}
        for motion, reel, message in (
            (None, {}, "no motion.json or film.json in "),
            (good | {"page": "none.html"}, {}, "motion.json: missing file none.html"),
            (good | {"score": "none.py"}, {}, "motion.json: missing file none.py"),
            (good | {"width": 720}, {}, "motion.json: width and height must be 1080 x 1920"),
            (good | {"fps": 29}, {}, "motion.json: fps must be one of: "),
            (good | {"duration": "4"}, {}, "motion.json: duration must be a number"),
            (good, {"fps": 29}, "reel.json: fps must be one of: "),
            (good, {"resolution": "9k"}, "reel.json: unknown resolution '9k'"),
            (good, {"quality": "best"}, "reel.json: unknown quality 'best'"),
        ):
            touch(Path("reel/data/reel.json"), json.dumps(reel).encode())
            if motion is not None:
                touch(Path("reel/data/motion.json"), json.dumps(motion).encode())
            for command, engine in (("render", "render"), ("cover", "still"), ("frames", "contact_sheet")):
                options = ("--at", "1") if command == "cover" else ()
                with (
                    self.subTest(message=message, command=command),
                    mock.patch(f"reelskit.motion.render.{engine}") as draw,
                    contextlib.redirect_stderr(io.StringIO()) as errors,
                ):
                    self.assertEqual(main([command, "reel", *options]), 2)
                    self.assertTrue(errors.getvalue().startswith(f"[FAIL] {message}"), errors.getvalue())
                    draw.assert_not_called()

    def write_text_film(self, reel: dict[str, Any], **changes: Any) -> None:
        touch(Path("Main.ttf"), tiny_font("A"))
        film = {"duration_s": 4, "size": [1080, 1920], "background": "#101018", "font": "Main.ttf"}
        touch(Path("reel/data/film.json"), json.dumps(film | {"scenes": [scene()]} | changes).encode())
        touch(Path("reel/data/reel.json"), json.dumps(reel).encode())

    def test_frames_of_a_text_film_use_the_settings_of_its_render(self) -> None:
        self.write_text_film({"platform": "tiktok", "fps": 50})
        for options, frames, zones in (
            ((), [20, 49, 99], None),
            (
                ("--at", "3", "0.5", "3.01", "--zones", "--out", "sheet.png"),
                [150, 25, 150],
                PLATFORMS["tiktok"].zones_for(VERTICAL),
            ),
        ):
            with self.subTest(options=options), mock.patch("reelskit.film.sheet.contact_sheet") as sheet:
                self.assertEqual(main(["frames", "reel", *options]), 0)
                spec, _, *arguments = sheet.call_args.args
                self.assertEqual((spec.fps, arguments[0], arguments[2]), (50, frames, zones))
        self.assertEqual(arguments[1], Path("sheet.png"))
        self.assertIn(f"saved a sheet of 3 frames: {Path('reel/out/frames.png')}", self.output.getvalue())

    def test_frames_of_a_text_film_refuse_what_its_render_refuses(self) -> None:
        for reel, changes, options, message in (
            ({}, {}, ("--at", "1", "4"), "4 s is outside the film, choose a moment from 0 to less than 4 s"),
            ({}, {}, ("--out", "sheet.jpg"), "--out must end with .png, not 'sheet.jpg'"),
            ({"platform": "vine"}, {}, (), "unknown platform 'vine'"),
            ({}, {"font": "none.ttf"}, (), "missing font file"),
            ({}, {"scenes": []}, (), "scenes is empty, add at least one scene"),
            ({}, {"provider": "none"}, (), "unknown provider 'none'"),
        ):
            self.write_text_film(reel, **changes)
            with self.subTest(message=message), mock.patch.object(FfmpegProvider, "stills") as draw:
                self.assertEqual(main(["frames", "reel", *options]), 2)
                self.assertIn(message, self.errors.getvalue())
                draw.assert_not_called()

    def test_allowed_addresses_and_folders_are_named_by_the_check_and_before_every_drawing(self) -> None:
        main(["init", "reel"])
        project = workspace.PROJECTS / "reel"
        path = project / "data" / "motion.json"
        film = json.loads(path.read_text(encoding="utf-8"))
        for folder in ("brand", "other/fonts"):
            Path(folder).mkdir(parents=True)
        network = {"allow_network": ["https://example.com", "http://127.0.0.1:8080"]}
        folders = {"allow_folders": ["brand", "other/fonts"]}
        warning = "[WARN] motion.json allows the film page to use https://example.com, http://127.0.0.1:8080\n"
        line = "The film page may also read: brand, other/fonts\n"
        refuse = mock.Mock(side_effect=ValueError("drawn"))
        for allowed in ({}, network, folders, network | folders):
            path.write_text(json.dumps(film | allowed), encoding="utf-8")
            for command, options in (("check", ()), ("render", ()), ("cover", ("--at", "1")), ("frames", ())):
                code, failure = (0, "") if command == "check" else (2, "[FAIL] drawn\n")
                with (
                    self.subTest(allowed=allowed, command=command),
                    mock.patch.multiple(
                        "reelskit.motion.render", **dict.fromkeys(("render", "still", "contact_sheet"), refuse)
                    ),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                    contextlib.redirect_stderr(io.StringIO()) as errors,
                ):
                    self.assertEqual(main([command, str(project), *options]), code)
                    self.assertEqual(errors.getvalue(), (warning if "allow_network" in allowed else "") + failure)
                    self.assertEqual(output.getvalue().count(line), int("allow_folders" in allowed))

    def test_frames_use_the_zones_of_the_platform_without_reading_the_footage(self) -> None:
        page = touch(Path("reel/page.html")).as_posix()
        touch(Path("reel/data/motion.json"), json.dumps({"page": page, "duration": 4}).encode())
        touch(Path("reel/data/reel.json"), b'{"platform": "tiktok"}')
        with (
            mock.patch("reelskit.delivery.settings.scan") as scan,
            mock.patch("reelskit.motion.render.contact_sheet") as sheet,
        ):
            self.assertEqual(main(["frames", "reel", "--zones"]), 0)
        scan.assert_not_called()
        self.assertEqual(sheet.call_args.args[4], PLATFORMS["tiktok"].zones_for(VERTICAL))

    def test_cover_explains_a_wrong_moment_format_and_project(self) -> None:
        touch(Path("reel/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        for project, options, message in (
            ("reel", ("--at", "4"), "4 s is outside the film"),
            ("reel", ("--at", "1", "--out", "cover.webp"), "choose a .png, .jpg, .jpeg file"),
            ("missing", ("--at", "1"), "no motion.json or film.json"),
        ):
            with self.subTest(message=message):
                self.assertEqual(main(["cover", project, *options]), 2)
                self.assertIn(message, self.errors.getvalue())

    def test_cover_refuses_a_folder(self) -> None:
        touch(Path("reel/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        for name in ("covers", "covers.png"):
            Path(name).mkdir()
            with self.subTest(name=name):
                self.assertEqual(main(["cover", "reel", "--at", "1", "--out", name]), 2)
                message = (
                    f"cannot save to {name}, it is a folder: give --out a file name that ends with .png, .jpg, .jpeg"
                )
                self.assertIn(message, self.errors.getvalue())

    def test_cover_refuses_a_folder_named_like_its_grid_file(self) -> None:
        touch(Path("reel/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        Path("cover.grid.png").mkdir()
        self.assertEqual(main(["cover", "reel", "--at", "1", "--out", "cover.png", "--grid"]), 2)
        self.assertIn("cannot save to cover.grid.png, it is a folder", self.errors.getvalue())

    def test_frames_refuse_a_wrong_output_before_the_browser_starts(self) -> None:
        touch(Path("reel/a.html"))
        touch(Path("reel/data/motion.json"), b'{"page": "reel/a.html", "duration": 4}')
        Path("sheets.png").mkdir()
        with mock.patch("reelskit.motion.render.contact_sheet") as sheet:
            for name, message in (
                ("sheet.txt", "--out must end with .png, not 'sheet.txt'"),
                ("sheet", "--out must end with .png, not 'sheet'"),
                ("sheets.png", "cannot save to sheets.png, it is a folder: give --out a file name that ends with .png"),
            ):
                with self.subTest(name=name):
                    self.assertEqual(main(["frames", "reel", "--out", name]), 2)
                    self.assertIn(message, self.errors.getvalue())
            sheet.assert_not_called()
            self.assertEqual(main(["frames", "reel", "--out", "SHEET.PNG"]), 0)
            self.assertEqual(sheet.call_args.args[3], Path("SHEET.PNG"))

    def test_render_needs_at_least_one_worker(self) -> None:
        for value in ("0", "-2", "two"):
            with self.subTest(value=value), self.assertRaises(SystemExit) as stopped:
                main(["render", "missing", "--workers", value])
            self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.errors.getvalue().count("argument --workers: must be a whole number, 1 or more"), 3)

    def test_render_refuses_an_option_for_the_other_engine(self) -> None:
        touch(Path("motion/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        touch(Path("film/data/film.json"), b"{}")
        for project, option, message in (
            ("motion", ("--provider", "hyperframes"), "--provider works only with film.json"),
            ("film", ("--workers", "2"), "--workers works only with motion.json"),
        ):
            with self.subTest(option=option[0]):
                self.assertEqual(main(["render", project, *option]), 2)
                self.assertIn(message, self.errors.getvalue())
        self.assertNotIn("Settings:", self.output.getvalue())

    def test_render_says_which_file_is_used_when_there_are_both(self) -> None:
        touch(Path("both/data/motion.json"), b'{"page": "a.html", "duration": 4}')
        touch(Path("both/data/film.json"), b"{}")
        self.assertEqual(main(["render", "both", "--provider", "ffmpeg"]), 2)
        self.assertIn("has motion.json and film.json, so motion.json is rendered", self.output.getvalue())
        self.assertIn("--provider works only with film.json", self.errors.getvalue())

    def test_repository_commands_explain_that_they_need_a_clone(self) -> None:
        for command in (["skills", "list"], ["skills", "sync"], ["ci", "--skip-tests"]):
            with self.subTest(command=command[0]):
                self.assertEqual(main(command), 2)
        self.assertEqual(self.errors.getvalue().count("needs a clone of the repository"), 3)
        self.assertIn(str(Path.cwd()), self.errors.getvalue())

    def test_folder_with_only_personal_skills_is_not_a_clone(self) -> None:
        touch(Path(".agents/skills/demo/SKILL.md"), b"---\nname: demo\ndescription: A personal skill\n---\n")
        Path("projects/reel").mkdir(parents=True)
        with contextlib.chdir("projects/reel"):
            for command in (["skills", "list"], ["skills", "sync"], ["ci", "--skip-tests"]):
                with self.subTest(command=command[0]):
                    self.assertEqual(main(command), 2)
        self.assertFalse(Path(".claude").exists())
        self.assertFalse(Path("projects/reel/.claude").exists())
        self.assertNotIn("A personal skill", self.output.getvalue())

    def test_skills_are_found_from_a_subfolder_of_the_clone(self) -> None:
        touch(Path(".agents/skills/demo/SKILL.md"), b"---\nname: demo\ndescription: A skill for the test\n---\n")
        Path("src/reelskit").mkdir(parents=True)
        Path("docs/deep").mkdir(parents=True)
        with contextlib.chdir("docs/deep"):
            self.assertEqual(main(["skills", "list"]), 0)
        self.assertIn("A skill for the test", self.output.getvalue())

    def test_ci_checks_the_examples_from_a_subfolder_of_the_clone(self) -> None:
        touch(Path(".agents/skills/demo/SKILL.md"), b"---\nname: demo\ndescription: A skill for the test\n---\n")
        Path("src/reelskit").mkdir(parents=True)
        shutil.copytree(Path(__file__).parents[1] / "templates" / "project", "examples/demo")
        motion = Path("examples/demo/data/motion.json")
        spec = json.loads(motion.read_text(encoding="utf-8"))
        spec["page"] = "examples/demo/film/index.html"
        motion.write_text(json.dumps(spec), encoding="utf-8")
        Path("docs").mkdir()
        with contextlib.chdir("docs"):
            self.assertEqual(main(["ci", "--skip-tests"]), 0)
        self.assertIn("projects: 1 checked, all follow the rules", self.output.getvalue())

    def test_recommendation_explains_itself_and_respects_the_project(self) -> None:
        main(["init", "match", "--content", "sport"])
        project = str(workspace.PROJECTS / "match")
        self.assertEqual(main(["recommend", project]), 0)
        self.assertRegex(self.output.getvalue(), r"fps +60 +60 +recommended")
        self.assertEqual(main(["recommend", project, "--content", "brand"]), 0)
        self.assertRegex(self.output.getvalue(), r"fps +30 +60 +recommended")

    def test_recommend_needs_an_existing_project(self) -> None:
        self.assertEqual(main(["recommend", "missing"]), 2)
        self.assertIn("no such project", self.errors.getvalue())

    def motion_project(self) -> str:
        """Create a project with a damaged clip. The engine only creates its files."""
        main(["init", "reel"])
        project = workspace.PROJECTS / "reel"
        page = touch(project / "film" / "index.html").as_posix()
        touch(project / "data" / "motion.json", json.dumps({"page": page, "duration": 4}).encode())
        touch(project / "video" / "broken.mp4")
        for name, output in (("render", 2), ("still", 3)):
            engine = mock.patch(f"reelskit.motion.render.{name}", side_effect=lambda *a, at=output, **_: touch(a[at]))
            self.enterContext(engine)
        self.enterContext(mock.patch("reelskit.delivery.stills.export", side_effect=lambda _, out: touch(out)))
        self.enterContext(mock.patch("reelskit.cli.render.has_sound", return_value=False))
        return str(project)

    def test_damaged_clip_is_one_warning_in_every_command_that_reads_the_footage(self) -> None:
        project = self.motion_project()
        failed = subprocess.CompletedProcess([], 1, "", "moov atom not found")
        self.enterContext(mock.patch("shutil.which", return_value="tool"))
        self.enterContext(mock.patch("subprocess.run", return_value=failed))
        self.enterContext(mock.patch("reelskit.cli.delivery.outdated", return_value=[]))
        render = ("render", project, "--skip-picture-check")
        for command in (("recommend", project), render, ("cover", project, "--at", "1")):
            with self.subTest(command=command[0]):
                self.errors.seek(0)
                self.errors.truncate()
                self.assertEqual(main([*command]), 0, self.errors.getvalue())
                broken, summary = self.errors.getvalue().splitlines()
                self.assertTrue(broken.startswith("[WARN] video/broken.mp4 is left out of the recommendation: "))
                self.assertTrue(summary.startswith("[WARN] no clip can be used"))

    def test_settings_given_by_hand_need_no_footage_scan(self) -> None:
        project = self.motion_project()
        render = ["render", project, "--skip-picture-check", "--fps", "30"]
        with mock.patch("reelskit.delivery.settings.scan", side_effect=RuntimeError("footage was read")) as scan:
            self.assertEqual(main([*render, "--size", "1080p"]), 0, self.errors.getvalue())
            self.assertEqual(main(["cover", project, "--at", "1", "--size", "1080p"]), 0, self.errors.getvalue())
            scan.assert_not_called()
            self.assertEqual(main(render), 2)
        self.assertEqual(self.errors.getvalue(), "[FAIL] footage was read\n")

    def test_profiles_list_every_choice(self) -> None:
        self.assertEqual(main(["profiles"]), 0)
        for name in ("gaming", "talking-head", "4k", "master", "youtube"):
            self.assertIn(name, self.output.getvalue())

    def test_profiles_show_the_loudness_of_a_platform(self) -> None:
        with mock.patch.dict(PLATFORMS, {"youtube": replace(PLATFORMS["youtube"], target_lufs=-13.5)}):
            self.assertEqual(main(["profiles"]), 0)
        platforms = self.output.getvalue().split("Loudness\n")[1].split("\n\n")[0]
        self.assertRegex(platforms, r"(?m)^youtube .*  -13\.5 LUFS$")
        self.assertRegex(platforms, r"(?m)^tiktok .*  not stated$")

    def test_events_show_only_the_requested_number(self) -> None:
        log = EventLog(workspace.EVENTS)
        for name in ("one", "two", "three"):
            log.append(Event("render_started", name))
        self.assertEqual(main(["events", "--last", "2"]), 0)
        self.assertNotIn("one", self.output.getvalue())
        with self.assertRaises(SystemExit):
            main(["events", "--last", "0"])

    def test_events_show_the_good_lines_and_warn_about_a_damaged_one(self) -> None:
        log = EventLog(workspace.EVENTS)
        log.append(Event("render_started", "first"))
        with log.path.open("a", encoding="utf-8") as handle:
            handle.write('{"event": "ren\n')
        log.append(Event("render_finished", "second"))
        self.assertEqual(main(["events"]), 0)
        self.assertIn("first", self.output.getvalue())
        self.assertIn("second", self.output.getvalue())
        self.assertIn("events.jsonl, line 2", self.errors.getvalue())

    def test_asset_scan_names_every_skipped_file_and_its_new_place(self) -> None:
        for name in ("loose.png", "pictures/a.txt", "photos/b.png", ".DS_Store"):
            touch(workspace.ASSETS / name)
        self.assertEqual(main(["assets", "scan"]), 0)
        folders = "animations/, brand/, copy/, fonts/, music/, photos/ {} video/"
        self.assertEqual(
            self.errors.getvalue().splitlines(),
            [
                "[WARN] skipped loose.png, move it to photos/ or brand/",
                f"[WARN] skipped pictures/a.txt, move it to {folders.format('or')}",
                f"[WARN] 2 files have no entry, because the scan reads only {folders.format('and')}",
            ],
        )
        self.assertIn("[OK] saved 1 entries.", self.output.getvalue())

    def test_asset_scan_gives_no_warning_when_every_file_is_read(self) -> None:
        touch(workspace.ASSETS / "photos" / "b.png")
        for _ in range(2):
            self.assertEqual(main(["assets", "scan"]), 0)
        self.assertEqual(self.errors.getvalue(), "")

    def test_loudness_of_a_missing_file_fails_with_its_own_message(self) -> None:
        self.assertEqual(main(["loudness", "missing.mp4"]), 2)
        self.assertIn("the file does not exist", self.errors.getvalue())

    def test_loudness_of_a_file_without_sound_is_a_failed_check(self) -> None:
        error = NoSoundTrackError("the file has no sound track: clip.mp4")
        self.enterContext(mock.patch("reelskit.cli.loudness.measure", side_effect=error))
        self.assertEqual(main(["loudness", "clip.mp4"]), 1)
        self.assertIn("[FAIL] the file has no sound track: clip.mp4", self.output.getvalue())

    def test_loudness_of_silence_says_it_is_silent(self) -> None:
        error = NoLoudnessError("the sound track is silent: quiet.mp4")
        self.enterContext(mock.patch("reelskit.cli.loudness.measure", side_effect=error))
        self.assertEqual(main(["loudness", "quiet.mp4"]), 1)
        self.assertIn("[FAIL] the sound track is silent: quiet.mp4", self.output.getvalue())
        self.assertNotIn("inf", self.output.getvalue())

    def test_webhook_serve_refuses_a_wrong_port(self) -> None:
        for value in ("70000", "-1", "65536"):
            with self.subTest(value=value), self.assertRaises(SystemExit) as stopped:
                main(["webhook", "serve", "--port", value])
            self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.errors.getvalue().count("argument --port: must be a whole number from 0 to 65535"), 3)

    def test_webhook_serve_prints_the_real_port_for_port_zero(self) -> None:
        server = mock.MagicMock()
        server.__enter__.return_value = server
        server.server_address = ("127.0.0.1", 49152)
        server.serve_forever.side_effect = KeyboardInterrupt()
        with (
            mock.patch.dict("os.environ", {"REELS_WEBHOOK_TOKEN": "test-secret-0123456789"}),
            mock.patch("reelskit.cli.integrations.make_server", return_value=server),
        ):
            self.assertEqual(main(["webhook", "serve", "--port", "0"]), 0)
        self.assertIn("listening on http://127.0.0.1:49152", self.output.getvalue())

    def test_asset_scan_tells_what_happened_to_old_entries(self) -> None:
        music, manifest = workspace.ASSETS / "music", workspace.ASSETS / "manifest.json"
        for name in ("song", "theme", "lost", "empty"):
            touch(music / f"{name}.mp3", name.encode())
        self.assertEqual(main(["assets", "scan"]), 0)
        content = json.loads(manifest.read_text(encoding="utf-8"))
        for entry in content["assets"]:
            if entry["path"] != "music/empty.mp3":
                entry |= {"license": f"CC0 {entry['id']}", "tags": ["a", "b"]}
        manifest.write_text(json.dumps(content), encoding="utf-8")
        (music / "song.mp3").replace(music / "theme.mp3")
        (music / "lost.mp3").unlink()
        (music / "empty.mp3").unlink()
        self.assertEqual(main(["assets", "scan"]), 0)
        for line in ("moved: music/song.mp3 -> music/theme.mp3", "removed: music/empty.mp3", "saved 2 entries."):
            self.assertIn(f"[OK] {line}", self.output.getvalue())
        warnings = self.errors.getvalue().splitlines()
        self.assertEqual(len(warnings), 2)
        removed = "removed the old entry of music/theme.mp3 (license: CC0 music-theme; tags: a, b), another entry has"
        self.assertIn(f"[WARN] {removed}", warnings[0])
        self.assertIn("[WARN] the scan did not find music/lost.mp3", warnings[1])
        self.assertIn("stays in manifest.json (license: CC0 music-lost; tags: a, b)", warnings[1])

    def test_events_are_empty_at_first(self) -> None:
        self.assertEqual(main(["events"]), 0)
        self.assertEqual(self.output.getvalue(), "No events.\n")


class RenderEventTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        (workspace.PROJECTS / "reel" / "data" / "motion.json").unlink()
        touch(Path("Main.ttf"))
        film = {"duration_s": 5, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.data = workspace.PROJECTS / "reel" / "data"
        (self.data / "film.json").write_text(json.dumps(film | {"scenes": [scene()]}), encoding="utf-8")
        self.plan(5)

    def plan(self, seconds: float) -> None:
        path = self.data / "reel.json"
        config = json.loads(path.read_text(encoding="utf-8")) | {"duration_s": seconds}
        path.write_text(json.dumps(config), encoding="utf-8")

    def render(self, outcome: Any, *options: str, folder: str = "") -> list[dict[str, Any]]:
        """Render without drawing. The finished file is no film, so nothing is checked in it."""
        with (
            mock.patch.object(FfmpegProvider, "available", return_value=True),
            mock.patch.object(FfmpegProvider, "render", side_effect=outcome) as self.job,
        ):
            project = folder or str(workspace.PROJECTS / "reel")
            self.code = main(["render", project, "--skip-loudness", "--skip-picture-check", *options])
        return EventLog(workspace.EVENTS).read()

    def picture_check(self, *options: str, **outcome: Any) -> str:
        """Render without drawing, with a prepared result of the picture check, and return everything printed."""
        out = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        shown = io.StringIO()
        with (
            mock.patch.object(FfmpegProvider, "available", return_value=True),
            mock.patch.object(FfmpegProvider, "render", return_value=out) as self.job,
            mock.patch("reelskit.motion.render.render", return_value=out),
            mock.patch("reelskit.cli.render.unexpected_parts", **outcome) as self.check,
            contextlib.redirect_stdout(shown),
            contextlib.redirect_stderr(shown),
        ):
            self.code = main(["render", str(workspace.PROJECTS / "reel"), "--skip-loudness", *options])
        return shown.getvalue()

    def test_preview_goes_to_its_own_file(self) -> None:
        full = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        events = self.render(lambda *arguments: arguments[2], "--from", "1", "--to", "3", "--fps", "30")
        self.assertEqual(self.code, 0)
        self.assertEqual(self.job.call_args.args[2], full.with_name("reel.preview.mp4"))
        self.assertEqual(self.job.call_args.args[5], Span(30, 90, 30))
        details = events[-1]["properties"]
        self.assertEqual((details["preview"], details["from"], details["to"]), (True, 1, 3))

    def test_checks_are_the_last_stage_of_a_whole_film(self) -> None:
        for options, expected in (((), 1), (("--from", "1", "--to", "3"), 0)):
            with self.subTest(options=options), contextlib.redirect_stdout(io.StringIO()) as output:
                self.render(lambda *arguments: touch(arguments[2]), *options)
                self.assertEqual(self.code, 0)
                self.assertEqual(output.getvalue().count("Render: checks\n[OK] file size"), expected)
                self.assertEqual(output.getvalue().count("Render: "), expected)

    def test_wrong_output_stops_before_the_render_and_its_events(self) -> None:
        for name in ("films", "films.mp4"):
            Path(name).mkdir()
        for name in ("film.xyz", "film", "films", "films.mp4"):
            for preview in ((), ("--from", "1", "--to", "3")):
                with self.subTest(name=name, preview=preview), contextlib.redirect_stderr(io.StringIO()) as errors:
                    self.assertEqual(self.render(None, "--out", name, *preview), [])
                    self.assertEqual(self.code, 2)
                    self.job.assert_not_called()
                    self.assertRegex(errors.getvalue(), r"--out must end with \.mp4|a folder: .* ends with \.mp4")

    def test_output_type_in_upper_case_is_rendered(self) -> None:
        events = self.render([touch(Path("FILM.MP4"))], "--out", "FILM.MP4")
        self.assertEqual((self.code, events[-1]["event"]), (0, "render_finished"))

    def test_loudness_after_a_render_is_short_and_warns_about_a_high_peak(self) -> None:
        out = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        for peak, warnings in ((-1.5, 0), (-0.7, 1)):
            sound = SoundLevels(-14.2, peak, 6, (Moment(0, -13), Moment(3, -25)))
            with (
                self.subTest(peak=peak),
                mock.patch.object(FfmpegProvider, "available", return_value=True),
                mock.patch.object(FfmpegProvider, "render", return_value=out),
                mock.patch("reelskit.cli.render.has_sound", return_value=True),
                mock.patch("reelskit.cli.loudness.measure", return_value=sound),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(main(["render", str(workspace.PROJECTS / "reel")]), 0)
                self.assertEqual(
                    output.getvalue().splitlines()[-1], "[OK] loudness -14.2 LUFS, target -14 LUFS (default)"
                )
                self.assertEqual(errors.getvalue().count("[WARN] true peak -0.7 dB is above the limit"), warnings)

    def test_project_in_the_current_folder_keeps_its_name(self) -> None:
        self.enterContext(contextlib.chdir(workspace.PROJECTS / "reel"))
        touch(Path("Main.ttf"))
        touch(Path("out/reel.mp4"))
        for folder in (".", str(Path("data", ".."))):
            with self.subTest(folder=folder):
                events = self.render(lambda *arguments: arguments[2], folder=folder)
                self.assertEqual(self.code, 0)
                self.assertEqual(self.job.call_args.args[2].name, "reel.mp4")
                self.assertEqual(events[-1]["project"], "reel")

    def configure_loop(self, value: object) -> None:
        path = self.data / "reel.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"loop": value}), encoding="utf-8")

    def test_loop_check_runs_only_for_a_whole_film_of_a_project_that_asks_for_it(self) -> None:
        def film(*arguments: Any) -> Path:
            return touch(arguments[2])

        for value, options, count in ((None, (), 0), (False, (), 0), (True, ("--to", "2"), 0), (True, (), 1)):
            if value is not None:
                self.configure_loop(value)
            with self.subTest(loop=value, options=options), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.render(film, *options)
                self.assertEqual(self.code, 0)
                self.assertEqual(errors.getvalue().count("[WARN] the loop check stopped: "), count)
                self.assertEqual(errors.getvalue().count("loop"), count)

    def test_result_of_the_loop_check_is_shown_when_only_the_preview_cannot_be_saved(self) -> None:
        self.configure_loop(True)
        own = touch(workspace.PROJECTS / "reel" / "out" / "reel.loop.mp4", b"my own film")
        loop = Loop(Path("reel.mp4"), 1080, 1920, 30, 90, "smooth", "none")
        with (
            mock.patch("reelskit.cli.loop.check", return_value=loop),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.render(lambda *arguments: touch(arguments[2]))
        self.assertEqual(self.code, 0)
        self.assertIn(f"[WARN] the loop check saved no preview: {own} is not a preview", errors.getvalue())
        self.assertNotIn("stopped", errors.getvalue())
        self.assertEqual(own.read_bytes(), b"my own film")

    def test_wrong_loop_stops_before_the_render(self) -> None:
        self.configure_loop("yes")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.render(None), [])
        self.assertEqual(self.code, 2)
        self.job.assert_not_called()
        self.assertIn("reel.json: loop must be true or false", errors.getvalue())

    def test_preview_refuses_the_full_file_and_a_wrong_range(self) -> None:
        full = str(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        for options in (("--from", "1", "--out", full), ("--from", "4", "--to", "9"), ("--to", "0")):
            with self.subTest(options=options):
                self.assertEqual(self.render(None, *options), [])
                self.assertEqual(self.code, 2)
                self.job.assert_not_called()

    def test_characters_missing_in_the_font_stop_the_render(self) -> None:
        touch(Path("Main.ttf"), tiny_font("ZW"))
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(self.render(None), [])
        self.assertEqual(self.code, 2)
        self.job.assert_not_called()
        message = "characters missing in Main.ttf, use another font or change the text: A (U+0041)"
        self.assertEqual(errors.getvalue(), f"[FAIL] scene 1: {message}\n")

    def test_render_says_how_clear_the_voice_is(self) -> None:
        advice = "it needs at least 10 dB to be clear: lower the volume of music or raise duck_db in film.json"
        for difference, expected in (
            (None, ""),
            (13.6, "[OK] voice is 14 dB above the music\n"),
            (9.6, "[OK] voice is 10 dB above the music\n"),
            (6.4, f"[WARN] voice is 6 dB above the music, {advice}\n"),
            (-2.6, f"[WARN] voice is 3 dB below the music, {advice}\n"),
        ):
            shown = io.StringIO()
            with (
                self.subTest(difference=difference),
                contextlib.redirect_stdout(shown),
                contextlib.redirect_stderr(shown),
                mock.patch("reelskit.cli.render.voice_over_music", return_value=difference),
            ):
                self.render(lambda *arguments: arguments[2], "--from", "1", "--to", "3")
                self.assertEqual(self.code, 0)
                self.assertEqual(
                    "".join(line for line in shown.getvalue().splitlines(True) if "music" in line), expected
                )

    def test_render_names_the_zoom_of_every_stabilized_clip(self) -> None:
        shown = io.StringIO()
        calm, weaker = Plan((), 1 / 1.084, 0.5, 0.5), Plan((), 0.8, 1, 0.512)
        with (
            contextlib.redirect_stdout(shown),
            contextlib.redirect_stderr(shown),
            mock.patch.object(console, "provide") as data,
        ):
            _report_steady([("walk.mp4", calm), ("run.mp4", weaker)])
        facts = [{"clip": "walk.mp4", "zoom": 0.084, "strength": 0.5}]
        facts.append({"clip": "run.mp4", "zoom": 0.25, "strength": 0.51})
        data.assert_called_once_with(stabilized=facts)
        advice = "Look at the clip in the film, a calmer recording gives a steadier picture"
        self.assertEqual(
            shown.getvalue(),
            "[OK] walk.mp4: stabilized, zoom 8%\n[WARN] run.mp4: stabilized, zoom 25%, strength 0.51 instead of 1.00, "
            f"because more would cut off too much. {advice}\n",
        )

    def test_shake_is_measured_before_the_render_of_a_film_that_asks_for_it(self) -> None:
        clip = touch(Path("walk.mp4")).as_posix()
        film = json.loads((self.data / "film.json").read_text(encoding="utf-8"))
        for value, expected in ((True, 1), (0.2, 1), (False, 0)):
            scenes = [scene(text="", clip={"file": clip, "stabilize": value})]
            (self.data / "film.json").write_text(json.dumps(film | {"scenes": scenes}), encoding="utf-8")
            with (
                self.subTest(value=value),
                mock.patch("reelskit.film.validation.clip_problems", return_value=[]),
                mock.patch("reelskit.cli.render.read_parts", return_value=[]) as read,
            ):
                self.render(lambda *arguments: arguments[2], "--from", "0", "--to", "1")
                self.assertEqual((self.code, read.call_count), (0, expected))

    def test_render_names_the_clips_that_are_too_loud_under_the_voice(self) -> None:
        shown = io.StringIO()
        with (
            contextlib.redirect_stderr(shown),
            mock.patch("reelskit.cli.render.loud_clips", return_value={2: 6, 3: -1}),
        ):
            self.render(lambda *arguments: arguments[2], "--from", "1", "--to", "3")
        advice = "it needs at least 10 dB to be clear: lower the volume of the clip"
        messages = [f"voice is 6 dB above the clip in scene 2, {advice}"]
        messages += [f"voice is 1 dB below the clip in scene 3, {advice}"]
        self.assertEqual(self.code, 0)
        self.assertIn("".join(f"[WARN] {message}\n" for message in messages), shown.getvalue())
        self.assertEqual({identify(message)[0] for message in messages}, {"audio.voice_level"})

    def test_unusable_voice_stops_the_render(self) -> None:
        with mock.patch("reelskit.cli.render.voice_over_music", side_effect=ValueError("voice.wav is silent")):
            events = self.render(None)
        self.assertEqual((self.code, events[-1]["event"]), (2, "render_failed"))
        self.job.assert_not_called()

    def test_another_planned_length_gives_a_warning_and_the_render_goes_on(self) -> None:
        out = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        for seconds, expected in ((5, 0), (30, 1)):
            self.plan(seconds)
            with self.subTest(seconds=seconds), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.render([out])
                self.assertEqual(self.code, 0)
                self.assertEqual(errors.getvalue().count("[WARN] different film lengths: "), expected)

    def test_animated_film_names_the_length_that_its_page_reports(self) -> None:
        out = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        page = touch(workspace.PROJECTS / "reel" / "page.html")
        film = {"page": page.as_posix(), "duration": 5}
        (self.data / "motion.json").write_text(json.dumps(film), encoding="utf-8")

        def draw(*_: Any, on_length: LengthReport, **options: Any) -> Path:
            on_length(9)
            return out

        with (
            mock.patch("reelskit.motion.render.render", side_effect=draw),
            mock.patch("reelskit.cli.render.has_sound", return_value=False),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(main(["render", str(workspace.PROJECTS / "reel"), "--skip-picture-check"]), 0)
        self.assertEqual(
            errors.getvalue(),
            "[WARN] different film lengths: 5 s in reel.json (duration_s), 5 s in motion.json (duration), "
            "9 s in the film page (duration in createFilm). "
            "The render uses motion.json, set the same length everywhere\n",
        )

    def test_animated_film_above_the_limit_is_refused_like_a_text_film(self) -> None:
        (self.data / "motion.json").write_text('{"page": "page.html", "duration": 600}', encoding="utf-8")
        touch(Path("page.html"))
        for command, code in (("check", 1), ("render", 2)):
            with self.subTest(command), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(main([command, str(workspace.PROJECTS / "reel")]), code)
                self.assertIn("[FAIL] motion.json: duration must be from 3 to 180 seconds", errors.getvalue())

    def test_black_frozen_and_silent_parts_are_warnings_that_show_how_to_allow_them(self) -> None:
        found = [Part("black", 12, 13.1), Part("silent", 2, 5)]
        shown = self.picture_check(return_value=found)
        self.assertEqual(self.code, 0)
        self.assertIn("[WARN] black picture from 12.0 s to 13.1 s\n[WARN] silence from 2.0 s to 5.0 s\n", shown)
        example = json.loads(shown[shown.index("{") :])
        self.assertEqual(allowed_parts(example), (found[0],))
        self.assertIn("[OK] no unexpected black, frozen or silent parts\n", self.picture_check(return_value=[]))

    def test_allowed_parts_and_the_scenes_of_a_text_film_are_expected(self) -> None:
        config = json.loads((self.data / "reel.json").read_text(encoding="utf-8"))
        config["allowed_parts"] = [{"kind": "silent", "start": 0, "end": 4}]
        (self.data / "reel.json").write_text(json.dumps(config), encoding="utf-8")
        out = workspace.PROJECTS / "reel" / "out" / "reel.mp4"
        self.picture_check(return_value=[])
        self.check.assert_called_once_with(out, (Part("silent", 0, 4), Part("frozen", 0, 2)))
        film = json.loads((self.data / "film.json").read_text(encoding="utf-8"))
        moving = scene(start=2, end=5, clip={"file": touch(Path("street.mp4")).as_posix()})
        (self.data / "film.json").write_text(json.dumps(film | {"scenes": [scene(), moving]}), encoding="utf-8")
        with mock.patch("reelskit.film.validation.clip_problems", return_value=[]):
            self.picture_check(return_value=[])
        self.check.assert_called_once_with(out, (Part("silent", 0, 4), Part("frozen", 0, 2)))
        motion = {"page": touch(self.data / "page.html").as_posix(), "duration": 5}
        (self.data / "motion.json").write_text(json.dumps(motion), encoding="utf-8")
        self.picture_check(return_value=[])
        self.check.assert_called_once_with(out, (Part("silent", 0, 4),))

    def test_picture_is_not_checked_in_a_preview_or_when_it_is_skipped(self) -> None:
        for options in (("--skip-picture-check",), ("--from", "1", "--to", "3")):
            with self.subTest(options=options):
                self.assertNotIn("black", self.picture_check(*options, return_value=[Part("black", 1, 2)]))
                self.assertEqual(self.code, 0)
                self.check.assert_not_called()

    def test_failed_picture_check_is_only_a_warning(self) -> None:
        for error in (RuntimeError("ffmpeg failed: broken"), FileNotFoundError("ffmpeg")):
            with self.subTest(error=error):
                message = f"[WARN] the film was not checked for black, frozen and silent parts: {error}\n"
                self.assertIn(message, self.picture_check(side_effect=error))
                self.assertEqual(self.code, 0)

    def test_loop_is_checked_after_the_picture(self) -> None:
        self.configure_loop(True)
        output = self.picture_check(return_value=[Part("black", 1, 2)])
        self.assertLess(output.index("[WARN] black picture"), output.index("[WARN] the loop check stopped: "))

    def test_wrong_allowed_part_stops_before_the_render(self) -> None:
        (self.data / "reel.json").write_text('{"allowed_parts": [{"kind": "still"}]}', encoding="utf-8")
        shown = self.picture_check()
        self.assertEqual(self.code, 2)
        self.assertIn("[FAIL] reel.json: allowed_parts item 1: missing fields: end, start\n", shown)
        self.job.assert_not_called()

    def test_failed_render_is_recorded_without_the_message(self) -> None:
        events = self.render([RuntimeError("ffmpeg failed: C:/Users/someone/film.mp4")])
        self.assertEqual(self.code, 2)
        self.assertEqual([event["event"] for event in events], ["render_started", "render_failed"])
        details = events[-1]["properties"]
        self.assertEqual((details["provider"], details["reason"]), ("ffmpeg", "engine error"))
        self.assertGreaterEqual(details["seconds"], 0)
        self.assertNotIn("someone", json.dumps(events))

    def test_every_kind_of_failure_closes_the_render(self) -> None:
        reasons = {KeyboardInterrupt: "stopped by the user", FileNotFoundError: "missing file", KeyError: "unexpected"}
        for kind, reason in reasons.items():
            with self.subTest(kind=kind.__name__), contextlib.suppress(KeyError):
                self.render([kind()])
            self.assertIn(reason, EventLog(workspace.EVENTS).read()[-1]["properties"]["reason"])

    def test_ctrl_c_during_render_warns_and_exits_130(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            events = self.render([KeyboardInterrupt()])
        self.assertEqual(self.code, 130)
        self.assertEqual(stderr.getvalue(), "[WARN] stopped by the user\n")
        self.assertEqual(events[-1]["event"], "render_failed")
        self.assertEqual(events[-1]["properties"]["reason"], "stopped by the user")

    def test_ctrl_c_in_webhook_serve_still_exits_with_success(self) -> None:
        server = mock.MagicMock()
        server.__enter__.return_value = server
        server.serve_forever.side_effect = KeyboardInterrupt()
        stderr = io.StringIO()
        with (
            mock.patch.dict("os.environ", {"REELS_WEBHOOK_TOKEN": "test-secret-0123456789"}),
            mock.patch("reelskit.cli.integrations.make_server", return_value=server),
            contextlib.redirect_stderr(stderr),
        ):
            code = main(["webhook", "serve"])
        self.assertEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "")

    def test_finished_render_is_recorded_with_its_time(self) -> None:
        out = touch(workspace.PROJECTS / "reel" / "out" / "reel.mp4")
        events = self.render([out])
        self.assertEqual(self.code, 0)
        self.assertEqual(events[-1]["event"], "render_finished")
        self.assertIn("seconds", events[-1]["properties"])


class ConsoleTests(unittest.TestCase):
    def test_status_labels_are_plain_text(self) -> None:
        self.assertEqual(console.status(True, "x"), "[OK] x")
        self.assertEqual(console.status(False, "x"), "[FAIL] x")

    def test_table_aligns_columns(self) -> None:
        lines = console.table(("A", "Bb"), [("xxx", "1"), ("y", "22")]).splitlines()
        self.assertEqual(lines, ["A    Bb", "---  --", "xxx  1", "y    22"])


if __name__ == "__main__":
    unittest.main()
