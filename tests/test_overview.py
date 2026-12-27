import contextlib
import io
import json
import os
import tempfile
import unittest
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.cli.columns import width
from reelskit.film.providers import FfmpegProvider
from reelskit.integrations.events import Event, EventLog
from reelskit.project import workspace
from reelskit.project.overview import Project, ordered, read_projects
from support import film_with_shared_files, scene, touch

NOON = datetime(2026, 1, 5, 12, tzinfo=UTC).timestamp()
HOUR = 3600
TEXT_FILM = {"duration_s": 5, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf", "scenes": [scene()]}


class OverviewTestCase(unittest.TestCase):
    """Starts with one project, ``reel``. All its files were saved at noon."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.dict(os.environ, {"COLUMNS": "80"}))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.reel = self.create("reel")

    def create(self, name: str, root: Path = workspace.PROJECTS) -> Path:
        project = root / name
        self.run_list("init", name, "--projects-root", root.as_posix())
        self.save_at(project, NOON)
        return project

    def save_at(self, project: Path, moment: float) -> None:
        for path in project.rglob("*"):
            if path.is_file():
                os.utime(path, (moment, moment))

    def change(self, path: Path) -> None:
        """Save a file now, which is after every event of these tests."""
        touch(path, path.read_bytes() if path.exists() else b"")

    def log(self, name: str, hours: float, project: str = "reel", **properties: str | int | float | bool) -> None:
        folder = {"folder": f"{workspace.PROJECTS.as_posix()}/{project}"}
        moment = datetime.fromtimestamp(NOON + hours * HOUR, UTC)
        EventLog(workspace.EVENTS).append(Event(name, project, folder | properties, moment))

    def read(self, name: str = "reel") -> Project:
        return next(project for project in read_projects([workspace.PROJECTS]) if project.name == name)

    def run_list(self, *options: str) -> str:
        """Run a command and return what it printed. It must succeed."""
        for stream in (self.output, self.errors):
            stream.seek(0)
            stream.truncate()
        self.assertEqual(main(list(options)), 0, self.errors.getvalue())
        return self.output.getvalue()

    def rows(self, *options: str) -> list[str]:
        return self.run_list("list", *options).split("\n\n")[0].splitlines()[2:]

    def names(self, *options: str) -> list[str]:
        return [row.split()[0] for row in self.rows(*options)]

    def json(self, *options: str) -> Any:
        return json.loads(self.run_list("list", "--json", *options))


class StatusTests(OverviewTestCase):
    def test_a_new_project_has_no_render_and_no_check(self) -> None:
        project = self.read()
        self.assertEqual((project.engine, project.length_s, project.platform), ("animated", 4, "all"))
        self.assertEqual((project.render, project.check, project.film, project.problem), (None, None, None, None))
        self.assertEqual(project.status, "unchecked")

    def test_the_last_check_decides(self) -> None:
        self.log("check_failed", 1, problems=2)
        self.assertEqual(self.read().status, "failed")
        self.log("check_passed", 2)
        self.assertEqual(self.read().status, "passed")

    def test_a_change_after_the_check_makes_it_old(self) -> None:
        for event in ("check_passed", "check_failed"):
            self.log(event, 1)
            for name in ("data/reel.json", "film/index.html", "data/a/deeper/file.json", "assets/logo.png"):
                with self.subTest(event=event, name=name):
                    self.change(self.reel / name)
                    self.assertEqual(self.read().status, "outdated")
                    self.save_at(self.reel, NOON)
                    self.assertNotEqual(self.read().status, "outdated")

    def test_notes_and_generated_files_do_not_make_a_check_old(self) -> None:
        self.log("check_passed", 1)
        for name in ("brief.md", "out/reel.mp4", "out/frames.png", "film/.cache", "film/__pycache__/score.pyc"):
            with self.subTest(name=name):
                self.change(self.reel / name)
                self.assertEqual(self.read().status, "passed")

    def test_a_shared_file_of_the_film_counts_as_a_part_of_the_project(self) -> None:
        self.write_text_film()
        self.log("check_passed", 1)
        self.assertEqual(self.read().status, "passed")
        self.change(Path("Main.ttf"))
        self.assertEqual(self.read().status, "outdated")

    def test_every_shared_file_of_a_text_film_counts_and_a_missing_one_is_named(self) -> None:
        film, names = film_with_shared_files(Path())
        self.write_text_film(**film)
        for name in names:
            os.utime(name, (NOON, NOON))
        self.log("check_passed", 1)
        self.assertEqual(self.read().status, "passed")
        for name in names:
            with self.subTest(name=name):
                content = Path(name).read_bytes()
                self.change(Path(name))
                self.assertEqual(self.read().status, "outdated")
                Path(name).unlink()
                self.assertEqual(self.read().status, "damaged")
                os.utime(touch(Path(name), content), (NOON, NOON))
        self.assertEqual(self.read().status, "passed")

    def test_a_shared_file_named_by_the_page_counts(self) -> None:
        page, photo = self.reel / "film" / "index.html", Path("work/assets/photos/Żółw.png")
        page.write_text("<style>h1 { background: url('/work/assets/photos/Żółw.png') }</style>", encoding="utf-8")
        for path in (page, touch(photo)):
            os.utime(path, (NOON, NOON))
        self.log("check_passed", 1)
        self.assertEqual(self.read().status, "passed")
        self.change(photo)
        self.assertEqual(self.read().status, "outdated")

    def write_text_film(self, **changes: Any) -> None:
        (self.reel / "data" / "motion.json").unlink(missing_ok=True)
        (self.reel / "data" / "film.json").write_text(json.dumps(TEXT_FILM | changes), encoding="utf-8")
        for path in (touch(Path("Main.ttf")), self.reel / "data" / "film.json"):
            os.utime(path, (NOON, NOON))

    def test_parameters_are_no_files(self) -> None:
        params = {"logo": {"type": "text", "default": "new.png"}, "file": {"type": "text", "default": "a.wav"}}
        path = self.reel / "data" / "motion.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"params": params}), encoding="utf-8")
        self.assertEqual((self.read().status, self.read().length_s), ("unchecked", 4))

    def test_the_engine_and_the_length_come_from_the_film_file(self) -> None:
        self.write_text_film()
        self.assertEqual((self.read().engine, self.read().length_s), ("text", 5))
        touch(Path("page/index.html"))
        self.write_text_film(composition="page/index.html", provider="hyperframes")
        self.assertEqual((self.read().engine, self.read().length_s), ("animated", 5))
        (self.reel / "data" / "film.json").unlink()
        self.assertEqual((self.read().engine, self.read().length_s, self.read().problem), (None, None, None))

    def test_a_missing_picture_behind_a_clip_is_named(self) -> None:
        clip = {"file": "clip.mp4", "fit": "contain", "fill": "image", "fill_image": "wall.jpg"}
        touch(Path("clip.mp4"))
        self.write_text_film(scenes=[scene(clip=clip)])
        self.assertEqual(self.read().problem, "film.json: missing file wall.jpg")
        touch(Path("wall.jpg"))
        self.assertIsNone(self.read().problem)

    def test_a_check_belongs_to_its_folder_and_not_to_a_namesake(self) -> None:
        touch(Path("examples/reel/brief.md"))
        self.log("check_passed", 1, folder="examples/reel")
        self.log("render_failed", 1, folder="examples/reel", reason="engine error")
        project = self.read()
        self.assertEqual((project.check, project.render), (None, None))

    def test_damaged_records_of_the_log_are_skipped(self) -> None:
        self.log("check_passed", 1)
        good = EventLog(workspace.EVENTS).read()[0]
        records: list[Any] = [
            [],
            good | {"properties": None},
            good | {"properties": {"folder": 5}},
            good | {"event": ["check_failed"]},
            good | {"event": "check_failed", "occurred_at": "yesterday"},
            good | {"event": "check_failed", "occurred_at": 5},
        ]
        with workspace.EVENTS.open("a", encoding="utf-8") as handle:
            handle.writelines(f"{json.dumps(record)}\n" for record in records)
            handle.write('{"event": "check_fai')
        self.assertEqual(self.read().status, "passed")


class RenderTests(OverviewTestCase):
    def film_at(self, hours: float) -> None:
        path = touch(self.reel / "out" / "reel.mp4")
        os.utime(path, (NOON + hours * HOUR, NOON + hours * HOUR))

    def rendered(self) -> tuple[str, float, bool] | None:
        render = self.read().render
        return (render.result, (render.at.timestamp() - NOON) / HOUR, render.outdated) if render else None

    def test_a_film_without_a_record_is_the_last_render(self) -> None:
        self.film_at(1)
        self.assertEqual(self.rendered(), ("finished", 1, False))
        self.assertEqual(self.read().film, "work/projects/reel/out/reel.mp4")

    def test_a_film_saved_somewhere_else_is_known_from_the_log(self) -> None:
        self.film_at(1)
        self.log("render_finished", 2, seconds=60)
        self.assertEqual(self.rendered(), ("finished", 2, False))

    def test_a_film_newer_than_the_log_wins(self) -> None:
        self.log("render_failed", 1, reason="engine error")
        self.film_at(2)
        self.assertEqual(self.rendered(), ("finished", 2, False))

    def test_a_failed_render_marks_the_project(self) -> None:
        self.film_at(1)
        self.log("check_passed", 2)
        self.log("render_failed", 3, reason="engine error")
        self.assertEqual(self.rendered(), ("failed", 3, False))
        self.assertEqual(self.read().status, "failed")

    def test_a_preview_a_film_with_other_values_and_a_stopped_render_say_nothing(self) -> None:
        self.log("render_finished", 1)
        self.log("render_finished", 2, preview=True)
        self.log("render_finished", 2.5, with_values=True)
        self.log("render_failed", 3, reason="stopped by the user")
        self.log("render_started", 4)
        self.assertEqual(self.rendered(), ("finished", 1, False))

    def test_a_change_during_the_render_is_not_in_the_film(self) -> None:
        self.log("render_finished", 3, seconds=2 * HOUR)
        self.film_at(3)
        self.assertEqual(self.rendered(), ("finished", 3, False))
        self.save_at(self.reel / "film", NOON + 2 * HOUR)
        self.assertEqual(self.rendered(), ("finished", 3, True))

    def test_the_last_moment_of_whole_seconds_counts_as_before(self) -> None:
        self.log("render_finished", 1)
        self.save_at(self.reel / "film", NOON + HOUR + 0.9)
        self.assertEqual(self.rendered(), ("finished", 1, False))


class DamagedTests(OverviewTestCase):
    def assert_damaged(self, reason: str, damage: Callable[[Path], object]) -> None:
        project = self.create(f"broken-{len(list(workspace.PROJECTS.iterdir()))}")
        damage(project)
        found = self.read(project.name)
        self.assertEqual(found.status, "damaged")
        self.assertIn(reason, found.problem or "")

    def test_every_kind_of_damage_has_a_short_reason(self) -> None:
        def write(name: str, content: bytes) -> Callable[[Path], object]:
            return lambda project: (project / "data" / name).write_bytes(content)

        samples: tuple[tuple[str, Callable[[Path], object]], ...] = (
            ("missing file: data/reel.json", lambda project: (project / "data" / "reel.json").unlink()),
            ("reel.json: invalid JSON", write("reel.json", b'{"slug": "x",')),
            ("reel.json: invalid JSON", write("reel.json", b"")),
            ("reel.json: must hold a JSON object", write("reel.json", b"[]")),
            ("reel.json: unknown platform 'vine'", write("reel.json", b'{"platform": "vine"}')),
            ("reel.json: is not saved as UTF-8", write("reel.json", '{"platform": "all"}'.encode("utf-16"))),
            ("motion.json: missing fields: duration, page", write("motion.json", b"{}")),
            ("too many brackets", write("motion.json", b"[" * 200_000)),
            ("(and 1 more)", write("motion.json", b'{"page": 5, "duration": "4"}')),
            ("motion.json: missing file work/projects/", lambda project: (project / "film" / "index.html").unlink()),
        )
        for reason, damage in samples:
            with self.subTest(reason=reason):
                self.assert_damaged(reason, damage)
        self.assertEqual(self.read().status, "unchecked")

    def test_a_folder_that_cannot_be_read_does_not_stop_the_list(self) -> None:
        self.create("other")
        denied = PermissionError(13, "Permission denied", str(self.reel / "data" / "reel.json"))
        with mock.patch("reelskit.project.overview._platform", side_effect=[denied, "all"]):
            rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum("damaged" in row for row in rows), 1)
        self.assertIn("cannot read reel.json: Permission denied", self.errors.getvalue())

    def test_the_parts_found_before_the_problem_are_shown(self) -> None:
        (self.reel / "data" / "reel.json").unlink()
        self.assertEqual(self.rows()[0].split(), ["reel", "animated", "4", "s", "never", "damaged", "-"])


class ListTests(OverviewTestCase):
    def test_the_table_shows_every_project(self) -> None:
        self.create("autumn")
        self.log("check_passed", 1, "autumn")
        self.log("render_finished", 1, "autumn")
        self.log("check_failed", 1, problems=1)
        day = f"{datetime.fromtimestamp(NOON + HOUR):%Y-%m-%d}"
        lines = self.run_list("list").splitlines()
        self.assertEqual(lines[0].split("  ")[0], "Name")
        self.assertEqual(lines[2].split(), ["autumn", "animated", "4", "s", day, "passed", "all"])
        self.assertEqual(lines[3].split(), ["reel", "animated", "4", "s", "never", "failed", "all"])
        note = "[WARN] reel: 1 problem in the last check, run `reels check work/projects/reel`\n"
        self.assertEqual(self.errors.getvalue(), note)

    def test_old_results_are_explained(self) -> None:
        self.log("check_passed", -2)
        self.log("render_failed", -2, reason="engine error")
        text = self.run_list("list")
        self.assertIn("failed, old  passed, old", text)
        self.assertIn("old: the project changed after this render or check", text)
        self.assertEqual(self.errors.getvalue(), "")

    def test_only_folders_with_a_plan_or_data_are_projects(self) -> None:
        for name in ("shared/logo.png", ".hidden/data/reel.json", "notes.txt", "started/brief.md"):
            touch(workspace.PROJECTS / name)
        self.assertEqual(self.names(), ["reel", "started"])

    def test_examples_are_shown_only_with_the_option(self) -> None:
        self.create("reel", Path("examples"))
        self.assertEqual(self.names(), ["reel"])
        self.assertEqual(self.names("--examples"), ["examples/reel", "reel"])

    def test_examples_without_a_clone_give_a_warning(self) -> None:
        self.assertEqual(self.names("--examples"), ["reel"])
        self.assertIn("[WARN] no examples/ here", self.errors.getvalue())
        self.assertEqual(self.json("--examples")["messages"][0]["code"], "examples.missing")

    def test_projects_of_another_folder(self) -> None:
        self.create("winter", Path("my films"))
        self.run_list("check", "my films/winter")
        self.assertEqual(self.names("--projects-root", "my films"), ["winter"])
        self.assertIn("passed", self.rows("--projects-root", "my films")[0])

    def test_no_projects(self) -> None:
        with contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())):
            text = self.run_list("list")
            self.assertIn("No projects in work/projects. Create one with `reels init my-first-film`, or", text)
            text = self.run_list("list", "--projects-root", "my films")
            self.assertIn('`reels init my-first-film --projects-root "my films"`', text)
            self.assertEqual(self.json()["data"], {"projects": []})
            self.assertEqual(list(Path().iterdir()), [])

    def test_failed_shows_damaged_and_failed_projects(self) -> None:
        for name in ("damaged", "failed", "repaired"):
            self.create(name)
        (workspace.PROJECTS / "damaged" / "data" / "reel.json").unlink()
        self.log("check_failed", 1, "failed")
        self.log("check_failed", -1, "repaired")
        self.assertEqual(self.names("--failed"), ["damaged", "failed"])

    def test_failed_says_when_there_is_nothing_to_show(self) -> None:
        self.create("other")
        self.log("check_passed", 1)
        text = self.run_list("list", "--failed")
        self.assertEqual(text.splitlines()[0], "No failed projects in 2.")
        self.assertIn("1 of them have no valid check", text)

    def test_json_has_four_keys_and_the_facts_of_every_project(self) -> None:
        self.log("check_failed", 1, problems=2)
        result = self.json()
        self.assertEqual(list(result), ["ok", "messages", "files", "data"])
        self.assertEqual((result["ok"], result["files"]), (True, []))
        self.assertEqual([message["code"] for message in result["messages"]], ["project.check_failed"])
        project = result["data"]["projects"][0]
        check = {"result": "failed", "at": "2026-01-05T13:00:00+00:00", "outdated": False, "detail": "2 problems"}
        self.assertEqual(project["check"], check)
        self.assertEqual((project["name"], project["folder"]), ("reel", "work/projects/reel"))
        self.assertEqual((project["status"], project["length_s"], project["render"]), ("failed", 4, None))
        self.assertEqual(self.errors.getvalue(), "")

    def test_the_table_fits_the_window(self) -> None:
        names = (
            "a-very-long-name-for-the-summer-campaign-in-gdansk-2026",
            "\u590f\u306e\u6620\u50cf" * 9,
            "z\u0307o\u0301\u0142ty",
        )
        for name in names:
            touch(workspace.PROJECTS / name / "data" / "reel.json", b"{}")
        self.log("render_failed", -1, reason="engine error")
        self.log("check_failed", -1)
        for columns in ("80", "72", "200"):
            with self.subTest(columns=columns), mock.patch.dict(os.environ, {"COLUMNS": columns}):
                table = self.run_list("list").split("\n\n")[0].splitlines()
                self.assertEqual(len(table), 6)
                self.assertLess(max(map(width, table)), int(columns))
                self.assertEqual(any("..." in row for row in table), columns != "200")

    def test_the_list_reads_the_log_once_and_never_runs_a_check_or_a_program(self) -> None:
        self.create("other")
        with (
            mock.patch.object(EventLog, "read", return_value=[]) as read,
            mock.patch("reelskit.project.config.check_project") as check,
            mock.patch("subprocess.Popen") as program,
        ):
            self.rows()
        self.assertEqual((read.call_count, check.call_count, program.call_count), (1, 0, 0))


class OrderTests(OverviewTestCase):
    def test_every_order_puts_unknown_values_last(self) -> None:
        for name, length in (("b-short", 3), ("c-long", 9), ("Damaged", 0)):
            data = touch(workspace.PROJECTS / name / "data" / "reel.json", b"{}").parent
            page = touch(workspace.PROJECTS / name / "film" / "index.html").as_posix()
            (data / "motion.json").write_text(json.dumps({"page": page, "duration": length}), encoding="utf-8")
            self.save_at(data.parent, NOON)
        self.log("render_finished", 1, "c-long")
        self.log("render_finished", 2, "reel")
        self.log("check_passed", 1, "b-short")
        self.log("check_failed", 1, "c-long")
        orders = {
            "name": ["b-short", "c-long", "Damaged", "reel"],
            "date": ["reel", "c-long", "b-short", "Damaged"],
            "length": ["b-short", "reel", "c-long", "Damaged"],
            "status": ["Damaged", "c-long", "reel", "b-short"],
        }
        for order, names in orders.items():
            with self.subTest(order=order):
                projects = ordered(read_projects([workspace.PROJECTS]), order)
                self.assertEqual([project.name for project in projects], names)
                self.assertEqual(self.names("--sort", order), names)


class RecordTests(OverviewTestCase):
    def events(self) -> list[dict[str, Any]]:
        return EventLog(workspace.EVENTS).read()

    def test_a_check_is_recorded_for_the_list(self) -> None:
        self.run_list("check", "work/projects/reel")
        self.assertEqual(self.read().status, "passed")
        config = self.reel / "data" / "reel.json"
        config.write_text(json.dumps({"slug": "reel", "format": "1:1"}), encoding="utf-8")
        self.assertEqual(main(["check", "work/projects/reel"]), 1)
        self.assertEqual([event["event"] for event in self.events()], ["check_passed", "check_failed"])
        self.assertEqual(self.events()[1]["project"], "reel")
        details = self.events()[1]["properties"]
        self.assertEqual(details["folder"], "work/projects/reel")
        self.assertEqual(details["problems"], self.errors.getvalue().count("[FAIL]"))

    def test_the_folder_is_the_same_however_the_path_is_written(self) -> None:
        for path in (str(self.reel.absolute()), "work/projects/reel/../reel", "work/projects/reel/"):
            with self.subTest(path=path):
                self.run_list("check", path)
                self.assertEqual(self.events()[-1]["properties"], {"folder": "work/projects/reel"})
                self.assertNotIn(os.path.basename(os.getcwd()), workspace.EVENTS.read_text(encoding="utf-8"))

    def test_a_project_outside_of_the_current_folder_is_recorded_without_its_path(self) -> None:
        with contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())):
            project = self.enterContext(tempfile.TemporaryDirectory())
            main(["check", project])
            details = self.events()[0]["properties"]
        self.assertEqual(details["folder"], os.path.basename(project))

    def test_a_wrong_path_is_not_a_project(self) -> None:
        self.assertEqual(main(["check", "work/projects/typo"]), 1)
        self.assertEqual(self.events(), [])

    def test_a_check_works_without_access_to_the_log(self) -> None:
        with mock.patch.object(EventLog, "append", side_effect=PermissionError(13, "Permission denied")):
            text = self.run_list("check", "work/projects/reel")
        self.assertIn("[OK]", text)
        self.assertIn("[WARN] the result is not saved for `reels list`", self.errors.getvalue())

    def test_a_render_is_recorded_with_its_folder(self) -> None:
        (self.reel / "data" / "motion.json").unlink()
        (self.reel / "data" / "film.json").write_text(json.dumps(TEXT_FILM), encoding="utf-8")
        touch(Path("Main.ttf"))
        with (
            mock.patch.object(FfmpegProvider, "available", return_value=True),
            mock.patch.object(FfmpegProvider, "render", side_effect=RuntimeError("engine")),
        ):
            self.assertEqual(main(["render", "work/projects/reel", "--skip-loudness"]), 2)
        self.assertEqual({event["properties"]["folder"] for event in self.events()}, {"work/projects/reel"})
        self.assertIn("failed", self.rows()[0])
        self.assertIn("[WARN] reel: the last render failed: engine error", self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
