import tempfile
import unittest
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from reelskit.schema import OBSOLETE, SpecError, build, read_object
from support import touch


@dataclass(frozen=True, slots=True)
class Part:
    name: str
    level: float = 1.0

    def __post_init__(self) -> None:
        if self.level < 0:
            raise ValueError("level cannot be negative")


@dataclass(frozen=True, slots=True)
class Whole:
    title: str
    count: int = 1
    ready: bool = False
    size: tuple[int, int] = (1, 1)
    note: str | None = None
    parts: tuple[Part, ...] = ()
    free: object = None
    named: Mapping[str, Part] = field(default_factory=dict)
    volume: float = field(default=0, metadata={OBSOLETE: True})


@dataclass(frozen=True, slots=True)
class Stretch:
    """Two fields with names that Python keeps for itself."""

    from_: float
    in_: str = "a"
    last_: int = 1


class KeywordTests(unittest.TestCase):
    def test_file_has_the_name_without_the_underscore(self) -> None:
        self.assertEqual(build(Stretch, {"from": 1, "in": "b", "last_": 2}, "a.json"), Stretch(1, "b", 2))

    def test_messages_show_the_name_from_the_file(self) -> None:
        for raw, problem in (
            ({}, "a.json: missing fields: from"),
            ({"from": "x"}, "a.json: from must be a number"),
            ({"from": 1, "from_": 1}, "a.json: unknown field from_, did you mean from?"),
        ):
            with self.subTest(raw=raw), self.assertRaises(SpecError) as caught:
                build(Stretch, raw, "a.json")
            self.assertEqual(caught.exception.problems, [problem])


class BuildTests(unittest.TestCase):
    def assert_problems(self, raw: object, *expected: str) -> None:
        with self.assertRaises(SpecError) as caught:
            build(Whole, raw, "a.json")
        self.assertEqual(caught.exception.problems, list(expected))

    def test_values_get_the_declared_types(self) -> None:
        raw = {"title": "A", "count": 2.0, "size": [3, 4], "note": None, "parts": [{"name": "B", "level": 2}]}
        whole = build(Whole, raw, "a.json")
        self.assertEqual(whole, Whole("A", 2, size=(3, 4), parts=(Part("B", 2.0),)))
        self.assertIsInstance(whole.count, int)
        self.assertIsInstance(whole.parts[0].level, float)

    def test_every_wrong_value_is_named_at_once(self) -> None:
        self.assert_problems(
            {"title": None, "count": 1.5, "ready": 1, "size": [1], "note": 5},
            "a.json: title must be text",
            "a.json: count must be a whole number",
            "a.json: ready must be true or false",
            "a.json: size must have 2 values",
            "a.json: note must be text",
        )

    def test_problems_inside_lists_name_the_item(self) -> None:
        self.assert_problems(
            {"title": "A", "parts": [{"name": "B"}, {"level": "x"}, {"name": "C", "level": -1}, 7]},
            "a.json: parts item 2: missing fields: name",
            "a.json: parts item 2: level must be a number",
            "a.json: parts item 3: level cannot be negative",
            "a.json: parts item 4 must be an object",
        )

    def test_problems_inside_an_object_with_free_names_name_the_entry(self) -> None:
        whole = build(Whole, {"title": "t", "named": {"any name": {"name": "a"}}}, "film.json")
        self.assertEqual(whole.named, {"any name": Part("a")})
        with self.assertRaises(SpecError) as error:
            build(Whole, {"title": "t", "named": {"wide": {"level": -1, "name": 5}, "tall": 3}}, "film.json")
        self.assertEqual(
            error.exception.problems,
            ["film.json: named wide: name must be text", "film.json: named tall must be an object"],
        )
        with self.assertRaisesRegex(SpecError, "film.json: named must be an object"):
            build(Whole, {"title": "t", "named": []}, "film.json")

    def test_numbers_must_be_finite_and_not_booleans(self) -> None:
        for value in (True, float("nan"), float("inf"), 10**400):
            with self.subTest(value=value):
                self.assert_problems({"title": "A", "count": value}, "a.json: count must be a whole number")

    def test_unknown_fields_and_other_shapes_are_rejected(self) -> None:
        self.assert_problems({"title": "A", "b": 1, "a": 1}, "a.json: unknown fields: a, b")
        self.assert_problems([], "a.json must be an object")

    def test_a_typing_error_gets_the_closest_name(self) -> None:
        self.assert_problems(
            {"title": "A", "cuont": 1, "Ready": True, "b": 1, "parts": [{"name": "B", "levle": 1}]},
            "a.json: unknown field Ready, did you mean ready?",
            "a.json: unknown field cuont, did you mean count?",
            "a.json: unknown fields: b",
            "a.json: parts item 1: unknown field levle, did you mean level?",
        )

    def test_an_obsolete_field_is_checked_but_never_suggested(self) -> None:
        self.assertEqual(build(Whole, {"title": "A", "volume": 1}, "a.json").volume, 1)
        self.assert_problems({"title": "A", "volume": "1"}, "a.json: volume must be a number")
        self.assert_problems({"title": "A", "volum": 1}, "a.json: unknown fields: volum")

    def test_a_field_typed_object_keeps_any_value(self) -> None:
        for value in (None, True, "auto", [1080, 1920]):
            with self.subTest(value=value):
                self.assertEqual(build(Whole, {"title": "A", "free": value}, "a.json").free, value)


class ReadTests(unittest.TestCase):
    def test_a_bom_changes_nothing(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for encoding in ("utf-8", "utf-8-sig"):
            with self.subTest(encoding=encoding):
                path = touch(root / "a.json", '{"title": "Żółć"}'.encode(encoding))
                self.assertEqual(read_object(path), {"title": "Żółć"})

    def test_unreadable_files_are_named(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        utf_16 = '{"title": "Reel"}'.encode("utf-16")
        for content, message in ((b"{", "invalid JSON"), (utf_16, "is not saved as UTF-8"), (b"[]", "must hold")):
            with self.subTest(content=content), self.assertRaisesRegex(SpecError, f"a.json: {message}"):
                read_object(touch(root / "a.json", content))


if __name__ == "__main__":
    unittest.main()
