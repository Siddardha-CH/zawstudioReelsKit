import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.output import replacing
from reelskit.film.providers import FfmpegProvider
from reelskit.project import sources, versions, workspace
from reelskit.project.assets import sha256_file
from reelskit.sound import meter
from reelskit.sound.loudness import NoSoundTrackError
from support import scene, touch
from test_sources import link_folder

FONT = "work/assets/fonts/Main.ttf"


@contextlib.contextmanager
def locked(*names: str) -> Iterator[None]:
    """Refuse to read files with these names, as Windows does while another program holds them open."""

    def read(path: Path) -> str:
        if path.name in names:
            raise PermissionError(13, "Permission denied", str(path))
        return sha256_file(path)

    with mock.patch.object(sources, "sha256_file", read), mock.patch.object(versions, "sha256_file", read):
        yield


class VersionTestCase(unittest.TestCase):
    """Runs the real commands on a computer without git and ffmpeg. The engine saves the text of a test as a film."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        self.enterContext(mock.patch.object(shutil, "which", return_value=None))
        self.job = self.enterContext(mock.patch.object(FfmpegProvider, "render"))
        self.run_reels("init", "reel")
        self.project = workspace.PROJECTS / "reel"
        self.out = self.project / "out"
        (self.project / "data" / "motion.json").unlink()
        touch(Path(FONT))
        self.film(text="A")

    def film(self, **changes: Any) -> None:
        content = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": FONT, "fps": 30}
        self.write("data/film.json", content | {"scenes": [scene(**changes)]})

    def write(self, name: str, content: dict[str, Any]) -> None:
        touch(self.project / name, json.dumps(content).encode())

    def run_reels(self, *arguments: str, code: int = 0) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(main([*arguments]), code, output.getvalue())
        return output.getvalue()

    def render(self, picture: str, *options: str, code: int = 0, then: Callable[[], object] | None = None) -> str:
        def engine(*arguments: Any) -> Path:
            out: Path = arguments[2]
            with replacing(out) as film:
                film.write_text(picture)
                if then is not None:
                    then()
            return out

        self.job.side_effect = engine
        return self.run_reels("render", str(self.project), "--skip-loudness", *options, code=code)

    def versions(self, *options: str, code: int = 0, answer: str | None = None) -> str:
        """Run ``reels versions``. Without an answer a question fails the test."""
        replies = AssertionError("an unexpected question") if answer is None else [answer]
        with mock.patch("builtins.input", side_effect=replies):
            return self.run_reels("versions", str(self.project), *options, code=code)

    def files(self) -> dict[str, str]:
        """Return the content of every film and the word JSON for a description."""
        return {
            path.name: "JSON" if path.suffix == ".json" else path.read_text() for path in sorted(self.out.iterdir())
        }

    def description(self, number: int) -> dict[str, Any]:
        content: dict[str, Any] = json.loads((self.out / f"reel-v{number:02d}.json").read_text(encoding="utf-8"))
        return content


class KeepTests(VersionTestCase):
    def test_two_renders_leave_two_films_and_two_descriptions(self) -> None:
        self.render("first", "--keep")
        self.assertIn("[OK] saved as version 2", self.render("second", "--keep"))
        expected = {"reel-v01.json": "JSON", "reel-v01.mp4": "first", "reel-v02.json": "JSON", "reel-v02.mp4": "second"}
        self.assertEqual(self.files(), expected | {"reel.mp4": "second"})
        self.render("third")
        self.assertEqual(self.files(), expected | {"reel.mp4": "third"})

    def test_render_without_the_option_leaves_one_file(self) -> None:
        for picture in ("first", "second"):
            self.render(picture)
            self.assertEqual(self.job.call_args.args[2], self.out / "reel.mp4")
        self.assertEqual(self.files(), {"reel.mp4": "second"})

    def test_description_tells_how_the_film_was_made(self) -> None:
        self.render("first", "--keep", "--quality", "master", "--out", str(self.root / "client" / "final.mp4"))
        details = self.description(1)
        self.assertEqual((self.root / "client" / "final.mp4").read_text(), "first")
        self.assertIsNotNone(datetime.fromisoformat(details["rendered_at"]).utcoffset())
        self.assertEqual(
            details["settings"],
            {
                "engine": "ffmpeg",
                "fps": 30,
                "size": "1080p",
                "width": 1080,
                "height": 1920,
                "quality": "master",
                "options": ["--quality master"],
            },
        )
        film = self.out / "reel-v01.mp4"
        self.assertEqual((details["film"]["sha256"], details["film"]["bytes"]), (sha256_file(film), 5))
        sources = {
            file["path"]: file["sha256"] for group in ("project_files", "assets") for file in details["sources"][group]
        }
        self.assertEqual(set(sources), {"brief.md", "data/film.json", "data/reel.json", FONT, *self.sample_files()})
        self.assertEqual(sources["data/film.json"], sha256_file(self.project / "data" / "film.json"))
        self.assertNotIn(self.root.name, json.dumps(details))

    def sample_files(self) -> set[str]:
        return {path.relative_to(self.project).as_posix() for path in (self.project / "film").iterdir()}

    def test_description_has_the_values_of_the_film(self) -> None:
        path = self.project / "data" / "film.json"
        params = {"name": {"type": "text", "default": "A"}, "price": {"type": "number", "default": 39}}
        self.write("data/film.json", json.loads(path.read_text(encoding="utf-8")) | {"params": params})
        self.render("first", "--keep", "--set", "name=New price", "--set", "price=49.5")
        self.assertEqual(self.description(1)["settings"]["options"], ['--set name="New price"', "--set price=49.5"])
        self.render("second", "--keep", "--set", "price=39")
        self.assertEqual(self.description(2)["settings"]["options"], [])

    def test_sources_are_the_ones_from_the_start_of_the_render(self) -> None:
        self.render("first", "--keep", then=lambda: self.film(text="B"))
        self.assertIn("Since version 1: changed data/film.json", self.versions())

    def test_failed_render_leaves_no_version_and_keeps_the_old_film(self) -> None:
        touch(self.out / "reel.mp4", b"old")

        def fail() -> None:
            raise RuntimeError("the engine stopped")

        self.render("half", "--keep", code=2, then=fail)
        self.assertEqual(self.files(), {"reel.mp4": "old"})
        self.render("first", "--keep")
        self.assertEqual(self.description(1)["version"], 1)

    def test_finished_film_stays_when_the_work_after_the_render_stops(self) -> None:
        touch(self.out / "reel.mp4", b"old")
        with mock.patch.object(versions, "measure", side_effect=KeyboardInterrupt):
            self.render("whole", "--keep", code=130)
        self.assertEqual(self.files(), {"reel-v01.mp4": "whole", "reel.mp4": "old"})
        with mock.patch.object(versions, "save", side_effect=OSError("the disk is full")):
            self.assertIn("the disk is full", self.render("other", "--keep", code=2))
        self.assertEqual(self.files(), {"reel-v01.mp4": "whole", "reel-v02.mp4": "other", "reel.mp4": "old"})
        self.render("last", "--keep")
        self.assertEqual([version.number for version in versions.load(self.out)[0]], [3])

    def test_stop_right_after_the_claim_leaves_the_number_free(self) -> None:
        self.render("usual")
        create, claims = Path.mkdir, []

        def stopped(folder: Path, *arguments: Any, **options: Any) -> None:
            create(folder, *arguments, **options)
            if folder.suffix == ".claim":
                claims.append(folder.name)
                raise KeyboardInterrupt

        with mock.patch.object(Path, "mkdir", stopped):
            self.render("half", "--keep", code=130)
        self.assertEqual((claims, self.files()), ([".version-1.claim"], {"reel.mp4": "usual"}))
        self.render("first", "--keep")
        self.assertEqual(self.description(1)["version"], 1)

    def test_claim_of_another_render_stays(self) -> None:
        claim = self.out / ".version-1.claim"
        claim.mkdir()
        self.render("second", "--keep")
        self.assertTrue(claim.is_dir())
        claim.rmdir()
        self.assertEqual(sorted(self.files()), ["reel-v02.json", "reel-v02.mp4", "reel.mp4"])

    def test_renders_at_the_same_time_take_different_numbers(self) -> None:
        def second() -> None:
            self.job.side_effect = lambda *arguments: touch(arguments[2], b"second")
            self.run_reels("render", str(self.project), "--skip-loudness", "--keep", "--fps", "24")

        self.render("first", "--keep", then=second)
        films = {number: (self.out / f"reel-v{number:02d}.mp4").read_text() for number in (1, 2)}
        self.assertEqual(films, {1: "first", 2: "second"})
        self.assertEqual([self.description(number)["settings"]["fps"] for number in (1, 2)], [30, 24])
        self.assertEqual([path for path in self.out.iterdir() if path.name.startswith(".")], [])

    def test_numbers_go_on_after_99_and_after_a_film_made_by_hand(self) -> None:
        touch(self.out / "reel-v98.mp4", b"by hand")
        for picture in ("a", "b", "c"):
            self.render(picture, "--keep")
        saved, problems = versions.load(self.out)
        self.assertEqual(
            ([version.film.name for version in saved], problems),
            (["reel-v99.mp4", "reel-v100.mp4", "reel-v101.mp4"], []),
        )
        self.assertEqual((self.out / "reel-v98.mp4").read_text(), "by hand")

    def test_number_in_the_name_of_the_project_is_not_a_version(self) -> None:
        renamed = self.project.rename(self.project.with_name("spring-v2026"))
        self.project, self.out = renamed, renamed / "out"
        self.render("usual")
        self.render("first", "--keep")
        self.assertEqual([version.film.name for version in versions.load(self.out)[0]], ["spring-v2026-v01.mp4"])

    def test_file_system_without_links_gets_a_copy(self) -> None:
        with mock.patch.object(os, "link", side_effect=OSError("not supported")):
            self.render("first", "--keep")
        self.assertFalse((self.out / "reel.mp4").samefile(self.out / "reel-v01.mp4"))
        self.assertEqual((self.out / "reel.mp4").read_text(), "first")

    def test_version_cannot_be_the_output_of_a_render(self) -> None:
        self.render("first", "--keep")
        self.job.reset_mock()
        names = ["reel-v01.mp4"]
        if (self.out / "REEL-V01.MP4").exists():
            names += ["reel-V01.mp4", "REEL-V01.MP4"]
        for name in names:
            with self.subTest(name):
                output = self.render("second", "--out", str(self.out / name), code=2)
                self.assertIn("is a saved version, choose another --out", output)
        self.job.assert_not_called()

    def test_film_made_by_hand_keeps_its_number_in_other_letters(self) -> None:
        touch(self.out / "reel-V01.mp4", b"by hand")
        self.render("first", "--keep")
        self.assertEqual(self.files(), {"reel-V01.mp4": "by hand", **self.version_files(2, "first")})

    def version_files(self, number: int, picture: str) -> dict[str, str]:
        """Return what the folder holds after one render with ``--keep``."""
        return {f"reel-v{number:02d}.mp4": picture, f"reel-v{number:02d}.json": "JSON", "reel.mp4": picture}

    def test_files_that_cannot_be_read_do_not_stop_the_render_or_the_list(self) -> None:
        touch(self.project / "recordings" / "b.mov")
        touch(self.project / "recordings" / "a.mov")
        warning = (
            "[WARN] cannot read recordings/a.mov, recordings/b.mov, so a change there will not be noticed. "
            "Close the program that uses it, or connect its disk\n"
        )
        with locked("a.mov", "b.mov"):
            self.assertEqual(self.render("first", "--keep").count(warning), 1)
            self.assertEqual(self.files(), self.version_files(1, "first"))
            output = self.versions()
            self.assertEqual((output.count("[WARN]"), output.count(warning)), (1, 1))
            self.assertRegex(output, r"(?m)^1 .* not certain$")
        sums = {file["path"]: file["sha256"] for file in self.description(1)["sources"]["project_files"]}
        self.assertEqual((sums["recordings/a.mov"], sums["recordings/b.mov"]), (None, None))
        self.assertIsNotNone(sums["data/film.json"])
        output = self.versions()
        self.assertNotIn("[WARN]", output)
        self.assertIn("Since version 1: cannot compare recordings/a.mov, cannot compare recordings/b.mov\n", output)
        self.film(text="B")
        self.assertRegex(self.versions(), r"(?m)^1 .* changed since$")
        self.assertRegex(self.versions("--version", "1"), r"Since then +cannot compare recordings/a\.mov\n")

    def test_linked_folder_is_part_of_the_version(self) -> None:
        clip = touch(self.root / "footage" / "a.mov")
        link_folder(self.project / "recordings" / "raw", clip.parent)
        self.assertNotIn("cannot read", self.render("first", "--keep"))
        self.assertRegex(self.versions(), r"(?m)^1 .* same as now$")
        touch(clip, b"other")
        self.assertIn("Since version 1: changed recordings/raw/a.mov\n", self.versions())
        clip.unlink()
        clip.parent.rmdir()
        output = self.versions()
        self.assertIn("[WARN] cannot read recordings/raw, so", output)
        self.assertIn("Since version 1: cannot compare recordings/raw\n", output)


class MeasureTests(unittest.TestCase):
    def test_loudness_without_a_number_stays_empty(self) -> None:
        film = touch(Path(self.enterContext(tempfile.TemporaryDirectory())) / "film.mp4")
        heard = meter.SoundLevels(-14.04, -2, None, ())
        failures = (NoSoundTrackError(), meter.NoLoudnessError(), RuntimeError())
        for answer, expected in ((heard, -14), *((failure, None) for failure in failures)):
            with (
                self.subTest(answer=answer),
                mock.patch.object(meter, "measure", side_effect=[answer]) as measured,
            ):
                self.assertEqual(versions.measure(film, with_loudness=True).loudness_lufs, expected)
                self.assertIsNone(versions.measure(film, with_loudness=False).loudness_lufs)
                measured.assert_called_once()


class SettingTests(VersionTestCase):
    def setting(self, value: object) -> None:
        path = self.project / "data" / "reel.json"
        self.write("data/reel.json", json.loads(path.read_text(encoding="utf-8")) | {"keep_versions": value})

    def numbers(self) -> list[int]:
        return [version.number for version in versions.load(self.out)[0]]

    def test_project_setting_keeps_whole_films_in_final_quality(self) -> None:
        self.setting(value=True)
        self.render("first")
        self.render("preview", "--from", "1", "--to", "2")
        self.assertIn("a draft is not saved as a version", self.render("draft", "--quality", "draft"))
        self.assertEqual(self.numbers(), [1])
        self.render("draft", "--quality", "draft", "--keep")
        self.assertEqual(self.numbers(), [1, 2])

    def test_wrong_value_is_named_by_the_check_and_the_render(self) -> None:
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                self.setting(value)
                for command, code in (("render", 2), ("check", 1)):
                    output = self.run_reels(command, str(self.project), code=code)
                    self.assertIn("reel.json: keep_versions must be true or false", output)
        self.job.assert_not_called()

    def test_part_of_a_film_cannot_be_kept(self) -> None:
        output = self.render("part", "--keep", "--to", "2", code=2)
        self.assertIn("--keep saves only the whole film, remove --from and --to", output)
        self.job.assert_not_called()


class ListTests(VersionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.render("first", "--keep")
        self.film(text="B")
        self.render("second", "--keep")

    def rows(self) -> list[str]:
        return [line for line in self.versions().splitlines() if line[:1].isdigit()]

    def test_list_connects_versions_with_the_state_of_the_project(self) -> None:
        output = self.versions()
        self.assertRegex(output, r"(?m)^1 .* 0\.0 MB +changed since$")
        self.assertRegex(output, r"(?m)^2 .* 0\.0 MB +same as now$")
        self.assertIn("Since version 1: changed data/film.json\n", output)
        self.film(text="A")
        self.assertRegex(self.versions(), r"(?m)^1 .* same as now$")

    def test_many_changes_are_counted_and_shown_for_one_version(self) -> None:
        for index in range(8):
            touch(self.project / "film" / f"extra{index}.js")
        self.assertRegex(self.versions(), r"Since version 2: (added film/extra\d\.js, ){5}3 more\n")
        output = self.versions("--version", "2")
        self.assertEqual(output.count("added film/extra"), 8)
        self.assertIn("30 fps, 1080p (1080 x 1920), standard quality", output)

    def test_note_goes_to_the_newest_or_the_chosen_version(self) -> None:
        self.versions("--note", "  client liked\nthe ending, zażółć ")
        self.versions("--version", "1", "--note", "too fast")
        first, second = self.rows()
        self.assertTrue(first.endswith("  too fast"), first)
        self.assertTrue(second.endswith("  client liked the ending, zażółć"), second)
        self.versions("--note", "")
        self.assertTrue(self.rows()[1].endswith("same as now"))

    def test_unreadable_descriptions_do_not_hide_the_other_versions(self) -> None:
        good = (self.out / "reel-v02.json").read_text(encoding="utf-8")
        damaged = {
            "reel-v03.json": "{",
            "reel-v04.json": '{"version": 4}',
            "reel-v05.json": good,
            "reel-v06.json": good.replace('"version": 2', '"version": 6').replace(
                '"rendered_at": "', '"rendered_at": "x'
            ),
        }
        for name, content in damaged.items():
            touch(self.out / name, content.encode())
        touch(self.out / "notes.json", b"{")
        output = self.versions()
        self.assertEqual([row[0] for row in output.splitlines() if row[:1].isdigit()], ["1", "2"])
        for name in damaged:
            self.assertIn(f"[WARN] a version is left out: {name}: ", output)
        self.assertNotIn("notes.json", output)

    def test_missing_and_changed_films_are_named(self) -> None:
        (self.out / "reel-v01.mp4").unlink()
        touch(self.out / "reel.mp4", b"edited in place")
        output = self.versions()
        self.assertIn("[WARN] reel-v01.mp4 is missing, --remove 1 deletes its description", output)
        self.assertIn("[WARN] reel-v02.mp4 is not the saved film any more", output)

    def test_open_version_does_not_stop_the_list(self) -> None:
        with locked("reel-v01.mp4"):
            output = self.versions()
        self.assertIn("[WARN] reel-v01.mp4 cannot be read, so nobody knows whether it is still the saved", output)
        self.assertEqual([row[0] for row in output.splitlines() if row[:1].isdigit()], ["1", "2"])
        with mock.patch.object(versions, "read_object", side_effect=PermissionError):
            saved, problems = versions.load(self.out)
        self.assertEqual((saved, len(problems)), ([], 2))
        self.assertIn("reel-v01.json: cannot be read, close the program that has it open", problems)

    def test_number_of_two_projects_is_not_guessed(self) -> None:
        for kind in ("mp4", "json"):
            shutil.copyfile(self.out / f"reel-v01.{kind}", self.out / f"trailer-v01.{kind}")
        before = self.files()
        for options in (("--remove", "1", "--yes"), ("--version", "1", "--note", "a"), ("--version", "1")):
            with self.subTest(options=options):
                output = self.versions(*options, code=2)
                self.assertRegex(output, r"these films have the same number 1: (reel|trailer)-v01.*Move the ones")
        self.assertEqual(self.files(), before)
        self.versions("--version", "2")

    def test_wrong_questions_get_an_answer(self) -> None:
        self.assertIn("there is no version 7, only: 1, 2", self.versions("--version", "7", code=2))
        self.assertIn("--yes works only with", self.versions("--yes", code=2))
        self.assertIn("--remove takes the number itself", self.versions("--version", "1", "--remove", "2", code=2))
        self.assertIn("does not exist", self.run_reels("versions", "none", code=2))
        self.run_reels("init", "empty")
        empty = str(workspace.PROJECTS / "empty")
        self.assertIn("no saved versions yet: add --keep", self.run_reels("versions", empty))
        self.assertIn("no saved versions yet: add --keep", self.run_reels("versions", empty, "--note", "a", code=2))


class RemoveTests(VersionTestCase):
    def setUp(self) -> None:
        super().setUp()
        for picture in ("first", "second", "third"):
            self.render(picture, "--keep")
        touch(self.out / "reel-v07.mp4", b"by hand")
        self.all = self.files()

    def left_without(self, *numbers: int) -> dict[str, str]:
        removed = {f"reel-v{number:02d}.{kind}" for number in numbers for kind in ("mp4", "json")}
        return {name: content for name, content in self.all.items() if name not in removed}

    def test_only_a_yes_removes_the_shown_versions(self) -> None:
        self.versions("--version", "1", "--note", "client liked it")
        for answer in ("", "n", "2"):
            output = self.versions("--keep-last", "1", answer=answer)
            self.assertIn("Nothing was removed.", output)
            self.assertRegex(output, r"reel-v01\.mp4 .* client liked it\n(?s:.*)reel-v02\.mp4 ")
            self.assertNotIn("reel-v03", output)
        self.assertEqual(self.files(), self.all)
        self.versions("--keep-last", "1", answer=" Yes ")
        self.assertEqual(self.files(), self.left_without(1, 2))
        self.assertIn("There is nothing to remove.", self.versions("--keep-last", "1"))

    def test_nobody_to_answer_means_no(self) -> None:
        with mock.patch("sys.stdin", io.StringIO()):
            output = self.run_reels("versions", str(self.project), "--remove", "1", code=2)
        self.assertIn("nobody answered the question. Add --yes to skip it", output)
        self.assertEqual(self.files(), self.all)

    def test_yes_removes_one_version_without_a_question(self) -> None:
        self.versions("--remove", "2", "--yes")
        self.assertEqual(self.files(), self.left_without(2))
        self.versions("--remove", "3", "--yes")
        self.assertEqual((self.out / "reel.mp4").read_text(), "third")

    def test_film_that_is_not_the_saved_one_stays(self) -> None:
        for number, code in ((7, 2), (1, 1)):
            touch(self.out / "reel-v01.mp4", b"other film")
            with self.subTest(number=number):
                self.versions("--remove", str(number), "--yes", code=code)
                self.assertEqual(self.files(), self.all | {"reel-v01.mp4": "other film"})
        self.versions("--keep-last", "1", "--yes", code=1)
        self.assertEqual(self.files(), self.left_without(2) | {"reel-v01.mp4": "other film"})

    def test_description_of_a_missing_film_can_be_removed(self) -> None:
        (self.out / "reel-v01.mp4").unlink()
        self.versions("--remove", "1", "--yes")
        self.assertEqual(self.files(), self.left_without(1))

    @unittest.skipUnless(os.name == "nt", "other systems remove an open file")
    def test_open_film_keeps_its_description(self) -> None:
        with (self.out / "reel-v01.mp4").open("rb"):
            output = self.versions("--remove", "1", "--yes", code=2)
        self.assertIn("close the program that has it open", output)
        self.assertEqual(self.files(), self.all)


if __name__ == "__main__":
    unittest.main()
