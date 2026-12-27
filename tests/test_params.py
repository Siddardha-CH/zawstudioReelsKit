import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.film.spec import load_spec as load_film
from reelskit.motion.spec import load_spec as load_motion
from reelskit.project.params import (
    MAX_NAME_LENGTH,
    NOTHING,
    Chosen,
    Entry,
    Value,
    as_text,
    choose,
    file_part,
    fill_texts,
    from_file,
    page_script,
)
from reelskit.schema import SpecError
from support import scene, touch

PRICE = {"type": "number", "default": 39, "min": 0, "max": 9999}
NAME = {"type": "text", "default": "Winter jacket", "max_length": 20}
PIECES = {"type": "integer", "default": 5, "min": 1}
IS_NEW = {"type": "boolean", "default": False}
FILM = {"params": {"price": PRICE, "name": NAME, "pieces": PIECES, "is_new": IS_NEW}}


def written(**values: str) -> dict[str, Entry]:
    return {name: Entry(f"--set {name}", value, written=True) for name, value in values.items()}


class RulesTests(unittest.TestCase):
    def problems(self, params: object) -> list[str]:
        with self.assertRaises(SpecError) as error:
            choose({"params": params}, "film.json", NOTHING)
        return error.exception.problems

    def test_film_without_parameters_has_no_values(self) -> None:
        films: tuple[dict[str, Any], ...] = ({}, {"params": {}})
        for film in films:
            self.assertEqual(choose(film, "film.json", NOTHING), Chosen())

    def test_wrong_rules_are_named(self) -> None:
        for rules, message in (
            ({"type": "text"}, "missing fields: default"),
            ({"default": 1}, "missing fields: type"),
            ({"type": "text", "default": "", "maxlength": 3}, "unknown field maxlength, did you mean max_length?"),
            ({"type": "date", "default": ""}, "type must be one of: text, number, integer, boolean, not 'date'"),
            ({"type": "text", "default": "", "min": 1}, "min and max work only with the types number and integer"),
            ({"type": "number", "default": 1, "max_length": 2}, "max_length works only with the type text"),
            ({"type": "text", "default": "", "max_length": 0}, "max_length must be 1 or more"),
            ({"type": "number", "default": 1, "min": 3, "max": 2}, "min must not be above max"),
            ({"type": "number", "default": "39"}, "default must be a number such as 49 or 49.99, not '39'"),
            ({"type": "text", "default": "abc", "max_length": 2}, "default must have at most 2 characters, not 3"),
            ({"type": "integer", "default": 0, "min": 1}, "default must be 1 or more, not 0"),
        ):
            with self.subTest(rules=rules):
                self.assertEqual(self.problems({"price": rules}), [f"film.json: params: price: {message}"])

    def test_every_wrong_parameter_is_reported_at_once(self) -> None:
        self.assertEqual(self.problems([]), ["film.json: params must be an object"])
        found = self.problems({"old price": PRICE, "2nd": PRICE, "price": {"type": "x", "default": 1}, "name": 5})
        self.assertEqual(len(found), 4)
        self.assertRegex(found[0], "^film.json: params: the name 'old price' must start with a letter and have only ")

    def test_names_that_differ_only_in_the_case_of_letters_are_refused(self) -> None:
        advice = "differ only in the case of their letters, rename one of them"
        found = self.problems({"price": PRICE, "Price": NAME, "name": NAME, "PRICE": {"type": "x", "default": 1}})
        self.assertEqual(found[:2], [f"film.json: params: price and {name} {advice}" for name in ("Price", "PRICE")])
        self.assertEqual(len(found), 3)


class ValuesTests(unittest.TestCase):
    def values(self, **given: str) -> dict[str, Value]:
        return choose(FILM, "film.json", written(**given)).values

    def problems(self, given: dict[str, Entry]) -> list[str]:
        with self.assertRaises(SpecError) as error:
            choose(FILM, "film.json", given)
        return error.exception.problems

    def test_defaults_fill_the_other_parameters(self) -> None:
        self.assertEqual(self.values(), {"price": 39, "name": "Winter jacket", "pieces": 5, "is_new": False})
        self.assertEqual(
            self.values(price="49.99", is_new="TRUE"),
            {"price": 49.99, "name": "Winter jacket", "pieces": 5, "is_new": True},
        )

    def test_written_text_is_read_by_the_type(self) -> None:
        self.assertEqual(self.values(name="49", price=" 49.0 ")["name"], "49")
        self.assertEqual(json.dumps(self.values(price=" 49.0 ")["price"]), "49")
        self.assertEqual(self.values(name="true")["name"], "true")
        self.assertEqual(self.values(name="")["name"], "")

    def test_wrong_values_are_named_with_their_place(self) -> None:
        for name, value, message in (
            ("price", "abc", "must be a number such as 49 or 49.99, not 'abc'"),
            ("price", "", "must be a number such as 49 or 49.99, not ''"),
            ("price", "49,99", "must be a number such as 49 or 49.99, not '49,99'"),
            ("price", "nan", "must be a number such as 49 or 49.99, not 'nan'"),
            ("price", "1e3", "must be a number such as 49 or 49.99, not '1e3'"),
            ("price", "9" * 400, "must be a number such as 49 or 49.99, not 'Infinity'"),
            ("price", "-1", "must be from 0 to 9999, not -1"),
            ("pieces", "2.5", "must be a whole number, not '2.5'"),
            ("pieces", "0", "must be 1 or more, not 0"),
            ("is_new", "yes", "must be true or false, not 'yes'"),
            ("name", "x" * 21, "must have at most 20 characters, not 21"),
        ):
            with self.subTest(name=name, value=value):
                self.assertEqual(self.problems(written(**{name: value})), [f"--set {name}: {message}"])

    def test_json_values_keep_their_own_type(self) -> None:
        for name, value in (("price", "49"), ("price", True), ("price", None), ("name", 49), ("is_new", 1)):
            with self.subTest(name=name, value=value):
                self.assertEqual(len(self.problems({name: Entry("offer.json", value)})), 1)
        chosen = choose(FILM, "film.json", {"price": Entry("offer.json", 49.0), "pieces": Entry("offer.json", 5)})
        self.assertEqual((json.dumps(chosen.values["price"]), chosen.changed), ("49", {"price": 49}))

    def test_unknown_names_get_a_suggestion(self) -> None:
        found = self.problems(written(Prise="1", colour="red", price="x"))
        self.assertEqual(
            found,
            [
                "--set Prise: there is no parameter 'Prise', did you mean price?",
                "--set colour: there is no parameter 'colour', use one of: price, name, pieces, is_new",
                "--set price: must be a number such as 49 or 49.99, not 'x'",
            ],
        )
        with self.assertRaisesRegex(SpecError, "^--set price: film.json has no parameters, describe price in its par"):
            choose({}, "film.json", written(price="1"))

    def test_file_with_values_is_named(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        found = self.problems(from_file(touch(root / "offer.json", b'{"price": "49", "nme": "A"}')))
        self.assertEqual(found[0], "offer.json: price: must be a number such as 49 or 49.99, not '49'")
        self.assertIn("offer.json: nme: there is no parameter 'nme'", found[1])


class NameTests(unittest.TestCase):
    def name(self, **given: str) -> str:
        return choose(FILM, "film.json", written(**given)).name

    def test_defaults_make_the_usual_film(self) -> None:
        self.assertEqual(self.name(), "")
        self.assertEqual(self.name(price="39.0", name="Winter jacket"), "")

    def test_values_are_readable_in_the_order_of_the_film(self) -> None:
        self.assertEqual(self.name(is_new="true", price="49.99"), "price-49.99.is_new-true")
        self.assertEqual(self.name(name="mug"), "name-mug")

    def test_values_that_look_the_same_get_different_names(self) -> None:
        texts = ("Sale", "sale", "SALE!", "sale?", "sal\u00e9", "sale/..", "\\sale", "", "!", "?")
        names = [self.name(name=text) for text in texts]
        self.assertEqual(len({name.lower() for name in names}), len(texts))
        for name in names:
            self.assertRegex(name, r"^[\w.-]+$")
        self.assertRegex(self.name(name="Summer sale"), r"^name-summer-sale\.[0-9a-f]{8}$")

    def test_text_with_a_dot_is_not_taken_for_another_parameter_or_a_preview(self) -> None:
        text = {"type": "text", "default": ""}
        film = {"params": {"a": text, "b": text, "size": {"type": "number", "default": 1}}}

        def name(**given: str) -> str:
            return choose(film, "film.json", written(**given)).name

        self.assertRegex(name(a="1.b-2"), r"^a-1\.b-2\.[0-9a-f]{8}$")
        self.assertEqual(name(a="1", b="2"), "a-1.b-2")
        self.assertRegex(name(a="x.preview"), r"^a-x\.preview\.[0-9a-f]{8}$")
        self.assertEqual(name(a="1", size="1.5"), "a-1.size-1.5")

    def test_long_values_stay_short_enough_for_a_file(self) -> None:
        film = {"params": {"text": {"type": "text", "default": ""}}}
        names = [choose(film, "film.json", written(text="ż" * 300 + end)).name for end in ("a", "b")]
        self.assertNotEqual(*names)
        for name in names:
            self.assertLessEqual(len(name), MAX_NAME_LENGTH + 9)

    def test_words_of_every_language_stay(self) -> None:
        self.assertEqual(file_part("Zażółć 5% taniej!"), "zażółć-5-taniej")
        self.assertEqual(file_part("ZAZ\u0307O\u0301L\u0301C\u0301"), file_part("zażóĺć"))


class SceneTextTests(unittest.TestCase):
    def fill(self, scenes: object, **values: Value) -> Any:
        return fill_texts({"scenes": scenes}, values, "film.json")["scenes"]

    def test_values_fill_every_scene_text(self) -> None:
        texts = [{"text": "{name}"}, {"text": "now { price } EUR", "size": 90}]
        scenes = [scene(text="{name}: {price}{price}"), {"start": 2, "end": 4, "texts": texts}]
        self.assertEqual(
            self.fill(scenes, name="{price}", price=49.5),
            [
                scene(text="{price}: 49.549.5"),
                {"start": 2, "end": 4, "texts": [{"text": "{price}"}, {"text": "now 49.5 EUR", "size": 90}]},
            ],
        )

    def test_other_braces_stay(self) -> None:
        for text in ("{}", "{1}", "{a b}", "{ }", "}{"):
            self.assertEqual(self.fill([scene(text=text)], price=1), [scene(text=text)])
        self.assertEqual(self.fill([scene(text="{price}")]), [scene(text="{price}")])

    def test_mark_without_a_parameter_names_its_scene(self) -> None:
        with self.assertRaises(SpecError) as error:
            self.fill([scene(text="{prize}"), scene(texts=[{"text": "A"}, {"text": "{x}"}])], price=1)
        self.assertEqual(
            error.exception.problems,
            [
                "film.json: scenes item 1: there is no parameter 'prize', did you mean price?",
                "film.json: scenes item 2: texts item 2: there is no parameter 'x', use one of: price",
            ],
        )

    def test_wrong_scenes_are_left_for_the_rules_of_a_scene(self) -> None:
        for scenes in (None, "{price}", [None, "{x}", {"text": 5}, {"texts": "{x}"}, {"texts": [5]}]):
            self.assertEqual(self.fill(scenes, price=1), scenes)

    def test_numbers_are_written_as_people_read_them(self) -> None:
        for value, text in (
            (49, "49"),
            (49.0, "49"),
            (49.99, "49.99"),
            (0.00001, "0.00001"),
            (-0.5, "-0.5"),
            (123456789012.5, "123456789012.5"),
            (True, "true"),
        ):
            self.assertEqual(as_text(value), text)


class EngineTests(unittest.TestCase):
    """The same description and the same values work in both film files."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        text = {"duration_s": 3, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        text["scenes"] = [scene(text="{name} {price}")]
        self.films = {"film.json": text, "motion.json": {"page": "a.html", "duration": 3}}

    def load(self, name: str, given: dict[str, Entry], params: object = FILM["params"]) -> Any:
        content = self.films[name] | ({} if params is None else {"params": params})
        path = touch(self.root / name, json.dumps(content).encode())
        return load_film(path, given=given) if name == "film.json" else load_motion(path, given=given)

    def test_both_engines_get_the_same_values(self) -> None:
        for name in self.films:
            with self.subTest(name):
                values = self.load(name, written(price="49")).params
                self.assertEqual(values, {"price": 49, "name": "Winter jacket", "pieces": 5, "is_new": False})
                self.assertEqual(self.load(name, {}).params["price"], 39)
                self.assertEqual(self.load(name, {}, None).params, {})
        self.assertEqual(self.load("film.json", written(price="49")).scenes[0].text, "Winter jacket 49")
        self.assertEqual(self.load("film.json", {}, None).scenes[0].text, "{name} {price}")

    def test_both_engines_refuse_the_same_values(self) -> None:
        for name in self.films:
            with self.subTest(name), self.assertRaisesRegex(SpecError, "^--set price: must be a number .*, not 'x'$"):
                self.load(name, written(price="x"))
            with self.subTest(name), self.assertRaisesRegex(SpecError, f"^{name}: params: price: missing fields"):
                self.load(name, {}, {"price": {"type": "text"}})

    def test_page_script_holds_the_values_as_json(self) -> None:
        script = page_script({"name": 'a "b" </script> \u2028 ż', "price": 49, "is_new": True})
        self.assertIn('{"name": "a \\"b\\" </script> \\u2028 \\u017c", "price": 49, "is_new": true}', script)
