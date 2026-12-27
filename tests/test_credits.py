import contextlib
import hashlib
import io
import json
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from reelskit.cli.app import main
from reelskit.project import workspace
from reelskit.project.assets import load_manifest, save_manifest, scan
from support import ROOT, touch

SONG = "work/assets/music/Żółty song.mp3"
PROJECT = workspace.PROJECTS / "reel"
BY = "https://creativecommons.org/licenses/by/4.0/"


class CreditsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def film(self, **fields: object) -> None:
        touch(PROJECT / "data" / "film.json", json.dumps(fields).encode())

    def asset(self, path: str, /, **fields: object) -> None:
        """Add a file to the shared assets, scan it and fill in its entry by hand."""
        file = touch(Path(path), path.encode())
        records = [record.to_dict() for record in scan(workspace.ASSETS).records]
        name = file.relative_to(workspace.ASSETS).as_posix()
        entries = [record | fields if record["path"] == name else record for record in records]
        manifest = workspace.ASSETS / "manifest.json"
        manifest.write_text(json.dumps({"assets": entries}), encoding="utf-8")

    def song(self, **fields: object) -> None:
        self.asset(
            SONG, **{"license": "CC BY 4.0", "author": "Jan Kowalski", "source": "https://example.org/1"} | fields
        )
        self.film(audio={"file": SONG})

    def run_command(self, *options: str, project: Path = PROJECT) -> tuple[int, str, str]:
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = main(["credits", str(project), *options])
        return code, output.getvalue(), errors.getvalue()

    def warnings(self) -> str:
        code, _, errors = self.run_command()
        self.assertEqual(code, 0)
        return errors

    def post(self) -> str:
        code, output, _ = self.run_command()
        self.assertEqual(code, 0)
        return output.splitlines()[1]

    def test_a_cc_by_track_gets_a_line_for_the_post(self) -> None:
        self.song(license="Creative Commons Attribution 4.0 International")
        code, output, errors = self.run_command()
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(
            output.splitlines(),
            [
                "Text for the post:",
                f'Music: "Żółty song" by Jan Kowalski (https://example.org/1), licensed under CC BY 4.0 ({BY})',
                "",
                "All files in the film:",
                '1. "Żółty song" (music)',
                "   Author: Jan Kowalski",
                "   Source: https://example.org/1",
                f"   License: CC BY 4.0, {BY}",
                "[OK] media and font files in the film: 1. This is help and not legal advice",
            ],
        )

    def test_the_title_comes_from_the_entry_and_stays_on_one_line(self) -> None:
        self.song(title="Lato\n nad Wisłą", author=" Ana\tNowak ")
        self.assertIn('Music: "Lato nad Wisłą" by Ana Nowak (', self.post())
        self.song(title=7)
        self.assertIn('Music: "Żółty song" by', self.post())

    def test_the_post_names_only_what_needs_a_credit(self) -> None:
        photo, logo = "work/assets/photos/sea.png", "work/assets/brand/logo.png"
        self.song()
        self.asset(photo, license="Stock License", author="Ana")
        self.asset(logo, license="unknown")
        self.asset("work/assets/fonts/Main.ttf", license="OFL-1.1")
        self.asset("work/assets/photos/free.png", license="CC0", author="Ola")
        self.film(audio=SONG, images=[photo, logo, "work/assets/photos/free.png"], font="work/assets/fonts/Main.ttf")
        code, output, _ = self.run_command()
        post, files = output.split("\n\n")
        self.assertEqual(code, 0)
        self.assertTrue(post.endswith(f'({BY}); Photo: "sea" by Ana, licensed under Stock License'))
        self.assertIn('3. "logo" (brand)\n   License: own work\n', files)
        self.assertIn('4. "free" (photo)\n   Author: Ola\n   License: CC0 1.0, https://creativecommons.org/', files)
        self.assertIn('5. "Main" (font)\n   License: SIL Open Font License 1.1, https://openfontlicense.org/', files)

    def test_an_asset_without_a_license_stops_the_command_with_its_name(self) -> None:
        for text in ("", "  ", "unknown"):
            with self.subTest(text):
                self.song(license=text)
                code, output, errors = self.run_command("--out", "credits.txt")
                place = "write it in the `license` field of its entry in work/assets/manifest.json"
                self.assertEqual((code, output), (1, ""))
                self.assertEqual(errors, f"[FAIL] {SONG} has no license: {place}\n")
                self.assertFalse(Path("credits.txt").exists())

    def test_an_asset_without_an_entry_needs_a_scan(self) -> None:
        touch(Path(SONG))
        self.film(audio=SONG)
        code, _, errors = self.run_command("--own")
        self.assertEqual(code, 1)
        self.assertIn(f"{SONG} has no license: run `reels assets scan` and write the license in", errors)

    def test_a_license_that_needs_an_author_stops_without_one(self) -> None:
        for author in ("", None, ["Ana"]):
            with self.subTest(author):
                self.song(author=author)
                code, _, errors = self.run_command()
                self.assertEqual(code, 1)
                self.assertIn(f"[FAIL] {SONG} needs its author for CC BY 4.0: write the name in the `author`", errors)

    def test_files_of_the_project_need_an_answer_only_once(self) -> None:
        touch(PROJECT / "assets" / "one.png")
        touch(PROJECT / "assets" / "two.png")
        self.film(images=[(PROJECT / "assets" / name).as_posix() for name in ("one.png", "two.png")])
        code, _, errors = self.run_command()
        self.assertEqual((code, errors.count("[FAIL]")), (1, 1))
        self.assertIn(f"{PROJECT.as_posix()}/assets/one.png, {PROJECT.as_posix()}/assets/two.png", errors)
        self.assertIn("add --own", errors)
        code, output, errors = self.run_command("--own")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn('No file in this film needs a credit in the post.\n\nAll files in the film:\n1. "one"\n', output)

    def test_a_non_commercial_license_gives_a_warning(self) -> None:
        self.song(license="CC BY-NC 4.0")
        warning = "CC BY-NC 4.0 does not allow commercial use, such as an advert or a film for a client"
        self.assertEqual(self.warnings(), f"[WARN] {SONG}: {warning}\n")

    def test_licenses_on_changed_versions_give_a_warning(self) -> None:
        photo = "work/assets/photos/sea.png"
        self.asset(photo, license="CC BY-SA 4.0", author="Ana", source="https://example.org/2")
        self.song(license="CC BY-ND 4.0")
        self.film(audio=SONG, image=photo)
        music, picture = self.warnings().splitlines()
        self.assertIn("CC BY-ND 4.0 does not allow changed versions, and Creative Commons counts a film with", music)
        self.assertIn("publish the film under CC BY-SA 4.0 or use the file as it is", picture)

    def test_an_incomplete_or_unknown_license_gives_a_warning(self) -> None:
        self.song(license="CC BY", source="")
        warnings = self.warnings()
        self.assertIn("no link to CC BY, write its version in the `license` field", warnings)
        self.assertIn("no link to the original, write it in the `source` field", warnings)
        self.assertIn("by Jan Kowalski, licensed under CC BY\n", self.run_command()[1])
        self.song(license="Stock License")
        self.assertIn("the kit does not know the license 'Stock License'", self.warnings())

    def test_a_file_replaced_under_the_same_name_gives_a_warning(self) -> None:
        self.song()
        Path(SONG).write_bytes(b"another track")
        self.assertEqual(
            self.warnings(),
            f"[WARN] {SONG}: the file changed after the last scan, so its entry in work/assets/manifest.json and this "
            "credit may belong to another file. Check the title, author, source and license there, "
            "then run `reels assets scan`\n",
        )
        save_manifest(workspace.ASSETS, scan(workspace.ASSETS).records)
        self.assertEqual(self.warnings(), "")

    def test_an_entry_without_a_sum_or_in_capital_letters_gives_no_warning(self) -> None:
        self.song()
        for text in ("", load_manifest(workspace.ASSETS)[0].sha256.upper()):
            with self.subTest(text):
                self.song(sha256=text)
                self.assertEqual(self.warnings(), "")

    def test_a_file_that_another_program_holds_open_still_gets_its_credit(self) -> None:
        self.song()
        with mock.patch.object(hashlib, "file_digest", side_effect=PermissionError(13, "Permission denied")):
            code, output, errors = self.run_command()
        self.assertEqual(code, 0)
        self.assertIn('Music: "Żółty song" by Jan Kowalski', output)
        self.assertIn(f"[WARN] {SONG}: cannot be read, so nobody knows whether its entry in", errors)
        self.assertIn("Close the program that uses it", errors)

    def test_a_name_saved_with_separate_marks_belongs_to_the_same_file(self) -> None:
        self.song(path=unicodedata.normalize("NFD", "music/Żółty song.mp3"))
        self.assertIn('Music: "Żółty song" by Jan Kowalski', self.post())

    def test_a_missing_file_gives_a_warning(self) -> None:
        self.song()
        self.film(audio=SONG, voice="gone.mp3")
        self.assertIn("reel/data/film.json: cannot find 'gone.mp3'. If the film uses such a file", self.warnings())

    def clip_of_two_recordings(self, **fields: object) -> list[Path]:
        """Add a film with the clip of a cut list. The recordings have different authors."""
        clip = touch(PROJECT / "video" / "cut-01.mp4")
        names = [f"work/assets/video/{name}.mp4" for name in ("town", "oven")]
        for name, author in zip(names, ("Tom Town", "Ola Oven"), strict=True):
            entry = {"license": "CC BY 4.0", "author": author, "source": "https://example.org/2"}
            self.asset(name, **entry | fields)
        cuts = [{"file": name, "from": 0, "to": 1} for name in names]
        touch(PROJECT / "data" / "cuts.json", json.dumps({"cuts": cuts}).encode())
        self.film(scenes=[{"clip": {"file": clip.as_posix()}}])
        return [Path(name) for name in names]

    def test_a_deleted_recording_of_a_cut_clip_keeps_its_credit(self) -> None:
        recordings = self.clip_of_two_recordings()
        everyone = self.post()
        self.assertIn("Tom Town", everyone)
        self.assertIn("Ola Oven", everyone)
        for recording in reversed(recordings):
            recording.unlink()
            with self.subTest(recording.name):
                self.assertEqual(self.post(), everyone)
                self.assertEqual(self.warnings(), "")

    def test_a_deleted_recording_without_a_license_is_named(self) -> None:
        town, oven = self.clip_of_two_recordings(license="")
        town.unlink()
        oven.unlink()
        code, _, errors = self.run_command()
        self.assertEqual((code, errors.count("[FAIL]")), (1, 2))
        self.assertIn(f"[FAIL] {town.as_posix()} has no license: write it in the `license` field of its entry", errors)
        save_manifest(workspace.ASSETS, [])
        code, _, errors = self.run_command()
        self.assertEqual(code, 1)
        self.assertIn(f"{oven.as_posix()} has no license: put it back, run `reels assets scan` and write", errors)
        self.assertNotIn("cut-01.mp4", errors)

    def test_out_saves_the_same_text_as_utf_8(self) -> None:
        self.song()
        out = Path("new/credits.txt")
        code, output, _ = self.run_command("--out", str(out))
        self.assertEqual(code, 0)
        self.assertTrue(output.startswith(out.read_text(encoding="utf-8")))
        self.assertIn("Żółty song".encode(), out.read_bytes())
        for name in ("credits.md", "new"):
            code, output, errors = self.run_command("--out", name)
            self.assertEqual((code, output), (2, ""))
            self.assertIn(".txt", errors)

    def test_a_new_project_needs_no_credits(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            main(["init", "reel"])
        code, output, errors = self.run_command()
        self.assertEqual((code, errors), (0, ""))
        self.assertIn(
            "Found no picture, video, sound or font files in this film, so there is nothing to credit.", output
        )

    def test_a_folder_without_a_film_is_refused(self) -> None:
        code, _, errors = self.run_command(project=Path("nothing"))
        self.assertEqual(code, 2)
        self.assertIn("no motion.json or film.json", errors)

    def test_a_run_in_another_folder_does_not_say_that_there_is_nothing_to_credit(self) -> None:
        touch(PROJECT / "data" / "motion.json", json.dumps({"page": (PROJECT / "film/index.html").as_posix()}).encode())
        touch(PROJECT / "film" / "index.html")
        self.assertEqual(self.run_command()[0], 0)
        with contextlib.chdir(PROJECT):
            code, output, errors = self.run_command(project=Path("."))
            self.assertEqual((code, output), (2, ""))
            self.assertIn("motion.json: missing file work/projects/reel/film/index.html. Run the command in", errors)
            Path("data/motion.json").unlink()
            touch(Path("data/film.json"), json.dumps({"font": "work/assets/fonts/Main.ttf"}).encode())
            code, output, errors = self.run_command(project=Path("."))
            self.assertEqual((code, output), (2, ""))
            self.assertIn("[FAIL] no file that this film names was found. Run the command in", errors)

    def test_the_examples_have_complete_credits(self) -> None:
        with contextlib.chdir(ROOT):
            for name in ("text-film", "animated-film"):
                with self.subTest(name):
                    code, output, errors = self.run_command(project=Path("examples") / name)
                    self.assertEqual((code, errors), (0, ""))
                    self.assertIn("License: SIL Open Font License 1.1", output)

    def test_a_scan_keeps_the_author_and_title(self) -> None:
        self.song(title="Lato")
        save_manifest(workspace.ASSETS, scan(workspace.ASSETS).records)
        self.assertEqual(load_manifest(workspace.ASSETS)[0].extra, {"author": "Jan Kowalski", "title": "Lato"})
