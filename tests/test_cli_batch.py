import csv
import json
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.film.providers import FfmpegProvider
from reelskit.project import finished_films
from reelskit.project.assets import sha256_file
from reelskit.project.results_owner import OWNER_FILE, claim
from reelskit.project.versions import FilmFacts
from reelskit.standards import MAX_UNCONFIRMED_FILMS
from support import touch
from test_cli_params import FILM, OUT, PARAMS, PROJECT, SCENES, ParamsTestCase

FILMS = OUT / "offers"
RESULTS = FILMS / "results.csv"
PAGE = PROJECT / "film" / "index.html"
THREE = "file,name,price\nfirst,Hat,19\nsecond,Coat,49\nthird,Scarf,9\n"


def rows_of(count: int) -> str:
    return "file,price\n" + "".join(f"film-{number:02},{number}\n" for number in range(1, count + 1))


class BatchTestCase(ParamsTestCase):
    """Renders the films of ``offers.csv``. The engine saves the values of a film instead of its picture."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch("reelskit.cli.batch.require_ffmpeg"))
        self.enterContext(
            mock.patch.multiple(
                "reelskit.cli.render",
                unexpected_parts=mock.Mock(return_value=[]),
                has_sound=mock.Mock(return_value=False),
            )
        )
        self.enterContext(mock.patch("reelskit.cli.batch.measure", side_effect=self.measure))
        self.render.side_effect = self.draw_film
        self.table(THREE)

    @staticmethod
    def measure(film: Path, with_loudness: bool) -> FilmFacts:
        return FilmFacts(sha256_file(film), film.stat().st_size, 4.5, None)

    @staticmethod
    def draw_film(spec: Any, _: Path, out: Path, *__: object, **___: object) -> Path:
        return touch(out, json.dumps(dict(spec.params)).encode())

    def table(self, text: str) -> None:
        touch(Path("offers.csv"), text.encode())

    def batch(self, *options: str, code: int = 0) -> str:
        """Run the command and forget the films of earlier runs."""
        self.render.reset_mock()
        return self.reels("batch", str(PROJECT), "offers.csv", *options, code=code)

    def rendered(self) -> list[str]:
        return [call.args[2].name for call in self.render.call_args_list]

    def results(self, separator: str = ",") -> list[dict[str, str]]:
        with RESULTS.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file, delimiter=separator))

    def outcomes(self) -> list[str]:
        return [row["result"] for row in self.results()]


class FilmsTests(BatchTestCase):
    def test_twenty_rows_give_twenty_films_with_one_command(self) -> None:
        self.table(rows_of(20))
        output = self.batch("--yes")
        names = [f"film-{number:02}.mp4" for number in range(1, 21)]
        self.assertEqual(self.rendered(), names)
        self.assertEqual([call.args[0].params["price"] for call in self.render.call_args_list], list(range(1, 21)))
        self.assertEqual(sorted(film.name for film in FILMS.glob("*.mp4")), names)
        self.assertIn("Film 20 of 20: row 21, film-20.mp4\n", output)
        self.assertIn(f"[OK] 20 of 20 films are ready in {FILMS}\n", output)

    def test_results_are_shown_and_saved_as_a_table(self) -> None:
        output = self.batch()
        self.assertIn("Row  File        Length  Result\n", output)
        self.assertIn("3    second.mp4  4.5 s   rendered\n", output)
        expected = {"row": "3", "file": "second.mp4", "length_s": "4.5", "result": "rendered"}
        self.assertEqual(self.results()[1], expected)

    def test_results_open_in_the_program_that_saved_the_table(self) -> None:
        self.table("file;price\na;49,90\n")
        self.batch()
        self.assertEqual(self.render.call_args.args[0].params["price"], 49.9)
        expected = {"row": "2", "file": "a.mp4", "length_s": "4,5", "result": "rendered"}
        self.assertEqual(self.results(";"), [expected])

    def test_films_get_their_names_from_a_column_or_from_their_values(self) -> None:
        self.table("name,price\nWinter Hat,19\nCoat,39\n")
        self.batch("--name", "name")
        self.assertEqual(self.rendered(), ["winter-hat.mp4", "coat.mp4"])
        self.table("price\n19\n39\n")
        self.batch()
        self.assertEqual(self.rendered(), ["reel.price-19.mp4", "reel.mp4"])

    def test_options_of_a_render_count_for_every_film(self) -> None:
        self.batch("--quality", "draft", "--size", "720p", "--fps", "60", "--workers", "1")
        for call in self.render.call_args_list:
            self.assertEqual(call.args[0].fps, 60)
        self.assertIn("--provider works only with film.json", self.batch("--provider", "ffmpeg", code=2))

    def test_another_shape_and_the_folder_of_reels_toml_have_their_own_place(self) -> None:
        self.batch()
        self.batch("--ratio", "1:1")
        shapes = [(call.args[0].width, call.args[0].height) for call in self.render.call_args_list]
        self.assertEqual(shapes, [(1080, 1080)] * 3)
        self.assertTrue((OUT / "offers.1x1" / "first.mp4").is_file())
        self.batch()
        self.assertEqual(self.rendered(), [])
        touch(Path("reels.toml"), b'output = "ready"')
        self.batch()
        self.assertTrue((Path("ready") / PROJECT.name / "offers" / "results.csv").is_file())

    def test_folder_of_another_project_is_refused_before_the_first_film(self) -> None:
        touch(Path("reels.toml"), b'output = "ready"')
        touch(Path("shop") / PROJECT.name / "data" / "reel.json")
        claim(Path("ready") / PROJECT.name, Path("shop") / PROJECT.name)
        self.assertIn("choose another output in reels.toml", self.batch(code=2))
        self.assertEqual(self.rendered(), [])
        self.assertFalse((Path("ready") / PROJECT.name / "offers").exists())

    def test_folder_in_output_belongs_to_the_project_after_a_batch(self) -> None:
        touch(Path("reels.toml"), b'output = "ready"')
        self.batch()
        self.assertTrue((Path("ready") / PROJECT.name / OWNER_FILE).is_file())

    def test_platform_from_reels_toml_renders_the_films_again(self) -> None:
        touch(PROJECT / "data" / "reel.json", b"{}")
        self.batch()
        touch(Path("reels.toml"), b'platform = "youtube"')
        self.batch()
        self.assertEqual(len(self.rendered()), 3)

    def test_usual_film_and_films_of_another_table_stay(self) -> None:
        other = touch(OUT / "reel.mp4"), touch(OUT / "sale" / "first.mp4")
        self.batch()
        self.assertEqual([file.read_bytes() for file in other], [b"x", b"x"])

    def test_batch_makes_no_versions(self) -> None:
        path = PROJECT / "data" / "reel.json"
        touch(path, json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"keep_versions": True}).encode())
        self.batch()
        self.assertEqual([file.name for file in OUT.iterdir()], ["offers"])


class SameNameTests(BatchTestCase):
    """Two tables with one name have one folder for their films."""

    def setUp(self) -> None:
        super().setUp()
        self.first = touch(Path("jan/offers.csv"), THREE.encode())
        self.second = touch(Path("feb/offers.csv"), THREE.replace("Coat", "Belt").encode())
        self.run_table(self.first)
        self.saved = self.films()

    def run_table(self, table: Path, *options: str, code: int = 0) -> str:
        self.render.reset_mock()
        return self.reels("batch", str(PROJECT), str(table), *options, code=code)

    def films(self) -> dict[str, bytes]:
        return {file.name: file.read_bytes() for file in FILMS.iterdir()}

    def test_films_of_another_table_are_not_replaced(self) -> None:
        other = touch(Path("feb/offers.tsv"), b"file\tprice\nfirst\t1\n")
        for table in (self.second, other):
            with self.subTest(table=table):
                message = json.loads(self.run_table(table, "--json", code=2))["messages"][0]
                places = f"{self.first.resolve()}, not of {table.resolve()}"
                self.assertEqual(message["code"], "batch.other_table")
                self.assertIn(f"{FILMS} holds the films of {places}. Rename one of the two tables", message["text"])
                self.assertEqual((self.rendered(), self.films()), ([], self.saved))

    def test_moved_table_leaves_its_folder(self) -> None:
        self.first.rename("jan/january.csv")
        self.run_table(self.second)
        self.assertEqual(self.rendered(), ["second.mp4"])
        touch(self.first, THREE.encode())
        self.assertIn("holds the films of", self.run_table(self.first, code=2))

    def test_same_table_by_another_path_is_the_same_table(self) -> None:
        paths = [Path("feb/../jan/offers.csv"), self.first.resolve()]
        if Path("JAN/OFFERS.CSV").is_file():
            paths.append(Path("JAN/OFFERS.CSV"))
        for path in paths:
            with self.subTest(path=path):
                self.run_table(path)
                self.assertEqual(self.rendered(), [])

    def test_folder_that_was_taken_during_the_question_is_refused(self) -> None:
        self.first.unlink()
        touch(self.second, rows_of(11).encode())
        others = touch(Path("mar/offers.csv"))

        def answer(_: str) -> str:
            finished_films.save(FILMS, others, {})
            return "y"

        with mock.patch("builtins.input", side_effect=answer):
            self.assertIn("holds the films of", self.run_table(self.second, code=2))
        self.assertEqual(self.rendered(), [])

    def test_name_that_no_folder_can_have_is_explained(self) -> None:
        usual = touch(OUT / "reel.mp4")
        for name, reason in (
            ("reel.mp4.csv", f"{usual} is a file"),
            ("con!.csv", "Windows keeps the name con for a device"),
        ):
            with self.subTest(name):
                table = touch(Path(name), THREE.encode())
                message = json.loads(self.run_table(table, "--json", code=2))["messages"][0]
                self.assertEqual(message["code"], "batch.folder")
                self.assertTrue(message["text"].endswith(f" the name of the table: {reason}. Rename {name}"), message)
        self.assertEqual(usual.read_bytes(), b"x")


class TextFilmTests(BatchTestCase):
    def test_values_are_in_the_scene_texts(self) -> None:
        (PROJECT / "data" / "motion.json").unlink()
        touch(Path("Main.ttf"))
        touch(PROJECT / "data" / "film.json", json.dumps(FILM | {"params": PARAMS, "scenes": SCENES}).encode())
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        draw = mock.patch.object(FfmpegProvider, "render", side_effect=lambda _, __, out, *___, **____: touch(out))
        provider = self.enterContext(draw)
        self.batch()
        texts = [[item.text for item in call.args[0].scenes] for call in provider.call_args_list]
        self.assertEqual(texts, [["Hat", "19 EUR"], ["Coat", "49 EUR"], ["Scarf", "9 EUR"]])
        self.assertIn("--workers works only with motion.json", self.batch("--workers", "2", code=2))


class SecondRunTests(BatchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.batch()

    def test_finished_films_that_did_not_change_are_not_rendered_again(self) -> None:
        output = self.batch()
        self.assertEqual(self.rendered(), [])
        self.assertIn("offers.csv: 3 of 3 films are finished and did not change\n", output)
        self.assertEqual(self.outcomes(), ["not changed"] * 3)

    def test_only_the_changed_and_the_new_rows_are_rendered(self) -> None:
        self.table(THREE.replace("Coat,49", "Coat,45") + "fourth,Belt,5\n")
        self.batch()
        self.assertEqual(self.rendered(), ["second.mp4", "fourth.mp4"])
        self.assertEqual(self.outcomes(), ["not changed", "rendered", "not changed", "rendered"])

    def test_row_in_another_place_is_the_same_film(self) -> None:
        self.table("name,file,price\nCoat,second,49.0\nHat,first,19\n")
        self.batch()
        self.assertEqual(self.rendered(), [])

    def test_changed_project_renders_every_film(self) -> None:
        for change in (
            lambda: touch(PAGE, PAGE.read_bytes() + b"<!-- new -->"),
            lambda: touch(PROJECT / "film" / "new.css"),
            lambda: self.save(params=PARAMS, duration=5),
        ):
            change()
            self.batch()
            self.assertEqual(len(self.rendered()), 3)
            self.batch()
            self.assertEqual(self.rendered(), [])

    def test_other_settings_render_every_film(self) -> None:
        for options in (["--quality", "draft"], ["--quality", "draft", "--fps", "60"], ["--size", "720p"]):
            with self.subTest(options=options):
                self.batch(*options)
                self.assertEqual(len(self.rendered()), 3)
        self.batch("--size", "720p", "--workers", "1")
        self.assertEqual(self.rendered(), [])

    def test_option_that_replaces_the_samples_of_the_film_renders_every_film(self) -> None:
        self.save(params=PARAMS, fps=30, samples=2)
        for options, samples in (([], 2), (["--fps", "30"], 16), (["--quality", "master"], 24)):
            with self.subTest(options=options):
                self.batch(*options)
                self.assertEqual([call.args[0].samples for call in self.render.call_args_list], [samples] * 3)
                self.batch(*options)
                self.assertEqual(self.rendered(), [])

    def test_deleted_or_edited_film_is_rendered_again(self) -> None:
        (FILMS / "first.mp4").unlink()
        touch(FILMS / "third.mp4", b"edited")
        self.batch()
        self.assertEqual(self.rendered(), ["first.mp4", "third.mp4"])

    def test_change_of_a_photo_that_one_row_names_renders_only_this_film(self) -> None:
        photo = touch(Path("work/assets/photos/hat.png"))
        self.save(params=PARAMS | {"photo": {"type": "text", "default": ""}})
        self.table("file,photo\nfirst,work/assets/photos/hat.png\nsecond,\n")
        self.batch()
        self.batch()
        self.assertEqual(self.rendered(), [])
        touch(photo, b"another picture")
        self.batch()
        self.assertEqual(self.rendered(), ["first.mp4"])

    def test_table_in_the_project_is_not_a_source_of_its_films(self) -> None:
        Path("offers.csv").unlink()
        table = PROJECT / "data" / "offers.csv"
        for text in (THREE, THREE.replace("49", "45")):
            touch(table, text.encode())
            self.render.reset_mock()
            self.reels("batch", str(PROJECT), str(table))
        self.assertEqual(self.rendered(), ["second.mp4"])

    def test_change_during_a_render_is_noticed_in_the_next_run(self) -> None:
        def draw(spec: Any, root: Path, out: Path, *_: object, **__: object) -> Path:
            touch(PAGE, PAGE.read_bytes() + b"<!-- new -->")
            return self.draw_film(spec, root, out)

        self.table("file,price\nfirst,1\n")
        with mock.patch.object(self.render, "side_effect", draw):
            self.batch()
        self.batch()
        self.assertEqual(self.rendered(), ["first.mp4"])


class FailureTests(BatchTestCase):
    def break_film(self, name: str, error: BaseException) -> None:
        def draw(spec: Any, root: Path, out: Path, *_: object, **__: object) -> Path:
            if spec.params["name"] == name:
                raise error
            return self.draw_film(spec, root, out)

        self.render.side_effect = draw

    def test_failed_row_does_not_stop_the_films_after_it(self) -> None:
        self.break_film("Coat", RuntimeError("the film page failed at 1 s: no photo\nat page.js:3"))
        output = self.batch(code=1)
        self.assertEqual(self.outcomes(), ["rendered", "failed: the film page failed at 1 s: no photo", "rendered"])
        self.assertIn("[FAIL] the film page failed at 1 s: no photo\nat page.js:3\n", output)
        self.assertIn(f"[FAIL] 2 of 3 films are ready in {FILMS}, look at row 3\n", output)
        self.render.side_effect = self.draw_film
        self.batch()
        self.assertEqual(self.rendered(), ["second.mp4"])

    def test_film_of_an_earlier_run_is_not_taken_for_the_new_one(self) -> None:
        self.batch()
        self.table(THREE.replace("Coat,49", "Coat,45"))
        self.break_film("Coat", ValueError("no"))
        self.batch(code=1)
        self.assertEqual(self.outcomes()[1], "failed: no (the file is an older film)")

    def test_stopped_run_shows_its_films_and_goes_on_later(self) -> None:
        self.break_film("Coat", KeyboardInterrupt())
        output = self.batch(code=130)
        self.assertIn("2    first.mp4   4.5 s   rendered\n", output)
        self.assertEqual(self.outcomes(), ["rendered", "not rendered", "not rendered"])
        self.render.side_effect = self.draw_film
        self.batch()
        self.assertEqual(self.rendered(), ["second.mp4", "third.mp4"])

    def test_film_with_a_failed_check_is_kept_but_not_ready(self) -> None:
        with mock.patch("reelskit.cli.render.report_file_size", side_effect=[0, 1, 0]):
            self.batch(code=1)
        self.assertEqual(self.outcomes(), ["rendered", "rendered, but a check failed", "rendered"])
        self.assertIn("look at row 3", self.batch(code=1))
        self.assertEqual(self.rendered(), [])
        self.assertEqual(self.outcomes(), ["not changed", "not changed, but a check failed", "not changed"])

    def test_results_that_another_program_has_open_are_known_before_the_first_render(self) -> None:
        locked = PermissionError(f"cannot replace {RESULTS}: close the program that has it open")
        with mock.patch("reelskit.cli.batch._save", side_effect=locked):
            self.assertIn("close the program that has it open", self.batch(code=2))
        self.assertEqual(self.rendered(), [])
        with mock.patch("reelskit.cli.batch._save", side_effect=[None, locked]):
            output = self.batch()
        self.assertIn(f"[WARN] the results were not saved: {locked}\n", output)
        self.assertEqual(len(self.rendered()), 3)

    def test_missing_ffmpeg_is_known_before_the_first_render(self) -> None:
        with mock.patch("reelskit.cli.batch.require_ffmpeg", side_effect=RuntimeError("ffmpeg was not found")):
            self.assertIn("ffmpeg was not found", self.batch(code=2))
        self.assertEqual(self.rendered(), [])


class QuestionTests(BatchTestCase):
    def ask(self, *answers: object, code: int = 0) -> tuple[str, int]:
        with mock.patch("builtins.input", side_effect=answers) as question:
            return self.batch(code=code), question.call_count

    def test_more_than_ten_films_need_a_yes(self) -> None:
        self.assertEqual(MAX_UNCONFIRMED_FILMS, 10)
        self.table(rows_of(11))
        output, _ = self.ask("n")
        self.assertIn("Nothing was rendered.\n", output)
        output, _ = self.ask(EOFError(), code=2)
        self.assertIn("nothing was rendered, because nobody answered the question. Add --yes to skip it", output)
        self.assertEqual((self.rendered(), FILMS.exists()), ([], False))
        self.ask("y")
        self.assertEqual(len(self.rendered()), 11)

    def test_question_counts_only_the_films_that_will_be_rendered(self) -> None:
        self.table(rows_of(10))
        self.assertEqual(self.ask()[1], 0)
        self.table(rows_of(20))
        self.assertEqual(self.ask()[1], 0)
        self.assertEqual(len(self.rendered()), 10)


class ProblemTests(BatchTestCase):
    def test_every_error_has_its_row_and_column_before_the_first_render(self) -> None:
        self.table(
            "file,name,price,prize\n"
            "first,A very long name,-1,x\n"
            "second,Coat\n"
            "FIRST,Hat,cheap,x\n"
            "..,Hat,1,x\n"
            "fifth,Hat,2,x\n"
        )
        output = self.batch("--yes", code=2)
        self.assertEqual(
            output.splitlines(),
            [
                "[FAIL] offers.csv, row 1, column prize: there is no parameter 'prize', did you mean price?",
                "[FAIL] offers.csv, row 2, column name: must have at most 12 characters, not 16",
                "[FAIL] offers.csv, row 2, column price: must be 0 or more, not -1",
                "[FAIL] offers.csv, row 3: needs 4 cells like row 1, not 2",
                "[FAIL] offers.csv, row 4, column price: must be a number such as 49 or 49.99, not 'cheap'",
                "[FAIL] offers.csv, row 4, column file: names the same film as row 2",
                "[FAIL] offers.csv, row 5, column file: must have a letter or digit for the name of a film, not '..'",
            ],
        )
        self.render.assert_not_called()
        self.assertFalse(FILMS.exists())
        self.assertEqual(self.events(), [])

    def test_two_rows_with_the_same_values_are_a_mistake(self) -> None:
        self.table("price\n19\n39\n19.0\n")
        self.assertIn("[FAIL] offers.csv, row 4: has the same values as row 2\n", self.batch(code=2))

    def test_table_needs_a_film_with_parameters(self) -> None:
        self.save()
        advice = "describe the columns of the table in its params first"
        self.assertIn(f"offers.csv: motion.json has no parameters, {advice}", self.batch(code=2))

    def test_film_that_is_wrong_without_the_table_is_reported_once(self) -> None:
        self.save(params=PARAMS, width=720)
        advice = "choose the output with --size and the shape with --ratio"
        wrong = f"motion.json: width and height must be 1080 x 1920, {advice}"
        self.assertEqual(self.batch(code=2), f"[FAIL] {wrong}\n")

    def test_wrong_film_of_one_row_names_the_row(self) -> None:
        (PROJECT / "data" / "motion.json").unlink()
        touch(Path("Main.ttf"))
        params = {"name": {"type": "text", "default": "Jacket"}}
        touch(PROJECT / "data" / "film.json", json.dumps(FILM | {"params": params, "scenes": SCENES[:1]}).encode())
        self.table("file,name\nfirst,Hat\nsecond,\n")
        self.assertIn("[FAIL] offers.csv, row 3: film.json: scenes item 1: text cannot be empty", self.batch(code=2))

    def test_missing_table_and_unknown_column_are_explained(self) -> None:
        output = self.batch("--name", "product", code=2)
        self.assertIn("offers.csv: there is no column 'product', use one of: file, name, price", output)
        Path("offers.csv").unlink()
        self.assertIn("the file does not exist: offers.csv", self.batch(code=2))


class JsonTests(BatchTestCase):
    def report(self, *options: str, code: int = 0) -> Mapping[str, Any]:
        content: Mapping[str, Any] = json.loads(self.batch(*options, "--json", code=code))
        return content

    def codes(self, *options: str, code: int = 0) -> Sequence[str]:
        return [message["code"] for message in self.report(*options, code=code)["messages"]]

    def test_every_film_has_its_row_values_and_the_data_of_its_render(self) -> None:
        content = self.report("--size", "720p")
        self.assertEqual(list(content["data"]), ["films"])
        first, second, _ = content["data"]["films"]
        self.assertEqual(
            {key: second[key] for key in ("row", "film", "params", "length_s", "ready", "result")},
            {
                "row": 3,
                "film": str(FILMS / "second.mp4"),
                "params": {"name": "Coat", "price": 49},
                "length_s": 4.5,
                "ready": True,
                "result": "rendered",
            },
        )
        self.assertEqual(second["details"]["settings"]["size"], "720p")
        self.assertEqual([film["details"]["params"]["price"] for film in (first, second)], [19, 49])
        self.assertEqual(self.report("--size", "720p")["data"]["films"][0]["details"], {})

    def test_every_message_has_a_code(self) -> None:
        film = ["batch.film", "render.done", "render.file_size", "picture.none"]
        self.assertEqual(
            self.codes(),
            ["batch.films", *film * 3, "file.saved", "batch.ready"],
        )
        self.table(rows_of(11))
        self.assertEqual(self.codes(code=2), ["batch.films", "argument.no_answer"])
        with mock.patch("reelskit.cli.console.confirmed", return_value=False):
            self.assertEqual(self.codes(), ["batch.films", "batch.nothing_rendered"])
        self.render.side_effect = RuntimeError("ffmpeg failed: no")
        self.table("price\n1\n")
        self.assertIn("batch.not_ready", self.codes(code=1))
        for text, codes in (
            ("price,prise\n-1,1\n", ["param.unknown", "param.value"]),
            ("price,name\n1\n2,b\n2,b\n", ["table.cells", "table.film_name"]),
            ("price,,price\n1,2,3\n", ["table.columns", "table.columns"]),
            ("price\n", ["table.format"]),
        ):
            with self.subTest(text=text):
                self.table(text)
                self.assertEqual(self.codes(code=2), codes)


if __name__ == "__main__":
    unittest.main()
