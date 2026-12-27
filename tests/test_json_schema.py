import contextlib
import copy
import functools
import json
import math
import re
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_type_hints
from unittest import mock

from reelskit.delivery.profiles import RATIOS
from reelskit.film.providers import get_provider
from reelskit.film.spec import FilmSpec
from reelskit.film.validation import validate_film
from reelskit.motion.timeline import load_sequence
from reelskit.project import theme
from reelskit.project.config import check_project, default_config, margin_problems, validate_config
from reelskit.project.json_schema import DOCS, FILES, address, build_schema
from reelskit.project.used_assets import used_assets
from reelskit.schema import SpecError
from support import ROOT, touch

TYPES: dict[str, Any] = {
    "string": str,
    "boolean": bool,
    "array": list,
    "object": dict,
    "null": type(None),
    "number": (int, float),
    "integer": (int, float),
}
NOTES = {"$schema", "$id", "title", "description", "default", "definitions"}
FOR_VS_CODE = {"enumDescriptions", "deprecationMessage", "patternErrorMessage"}
REEL = default_config("reel") | {
    "duration_s": 5,
    "elements": [{"name": "title", "x": 160, "width": 700, "y": 760, "height": 240}],
    "keep_versions": True,
    "loop": False,
    "lines": ["one"],
    "allowed_parts": [{"kind": "frozen", "start": 1, "end": 2}],
    "loudness_lufs": -14,
}
MOTION = {
    "page": "reel/page.html",
    "duration": 5,
    "score": "score.py",
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "samples": 4,
    "shutter": 0.5,
    "audio_lufs": -14,
    "allow_network": ["https://example.com"],
    "allow_folders": ["shared"],
}
SCENE = {
    "start": 0,
    "end": 4,
    "text": "A",
    "size": 96,
    "color": "#FFFFFF",
    "y": 860,
    "align": "left",
    "line_height": 1.2,
    "fade_s": 0.4,
    "font": "main.ttf",
    "boxes": [{"x": 200, "y": 700, "w": 300, "h": 300, "color": "#112233"}],
    "logo": {"x": 200, "y": 300, "w": 200},
    "clip": {"file": "walk.mp4", "from_s": 0, "fit": "cover", "volume": 0.5},
    "ratios": {
        "1:1": {
            "size": 80,
            "y": 400,
            "align": "center",
            "line_height": 1.3,
            "boxes": [],
            "logo": {"x": 200, "y": 200, "w": 90},
        }
    },
}
BLOCK = {"text": "B", "start": 4.2, "size": 80, "place": "top", "align": "center", "font": "main.ttf"} | {
    "ratios": {"16:9": {"place": "middle"}}
}
SOUND = {"file": "song.wav", "start_s": 0, "volume": 1, "fade_in_s": 0.5, "fade_out_s": 1}
WORDS = [{"text": "Hi", "start": 0}, {"text": "you", "start": 1}]
CAPTIONS = {"captions": [{"start": 0, "end": 2, "text": "Hi you", "words": WORDS}]}
FILM = {
    "duration_s": 5,
    "size": [1080, 1920],
    "background": "#000000",
    "font": "main.ttf",
    "scenes": [SCENE, {"start": 4, "end": 5, "texts": [BLOCK]}],
    "fps": 30,
    "provider": "ffmpeg",
    "audio_lufs": -14,
    "logo": "logo.png",
    "audio": SOUND,
}
SHOWN = {
    "file": "captions.json",
    "size": 56,
    "color": "#FFFFFF",
    "y": 1100,
    "font": "main.ttf",
    "box_color": "#000000",
} | {"ratios": {"16:9": {"size": 48, "y": 700}}}
MIXED = {name: FILM[name] for name in ("duration_s", "size", "background", "font")} | {
    "scenes": [{"start": 0, "end": 5, "text": "A"}],
    "voice": SOUND,
    "music": SOUND,
    "duck_db": 12,
    "captions": SHOWN,
}
TRACKED = MIXED | {
    "scenes": [{"start": 0.5, "end": 5, "text": "A", "name": "menu"}],
    "voice": None,
    "music": None,
    "duck_db": None,
    "tracks": [SOUND | {"role": "effect", "at": 0.5}, SOUND | {"role": "music", "scene": "menu", "at": -0.5}],
}
COMPOSITION = {"duration_s": 5, "composition": "reel/page.html"}
TIMELINE = {"parts": [["intro", 1], ["price", 0.5, {"overlap": 0.2, "gap": 0}]]}
DOCUMENTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("reel.json", REEL),
    ("motion.json", MOTION),
    ("film.json", FILM),
    ("film.json", MIXED),
    ("film.json", TRACKED),
    ("film.json", COMPOSITION),
    ("captions.json", CAPTIONS),
    ("timeline.json", TIMELINE),
)
VALUES: tuple[Any, ...] = (None, True, "", "x", "#123456", [], {}, -1, 0, 0.5, 5000)
BRAND_NAMES = ("brand.paper", "brand.headline", "brand.fade")
LEFT_TO_REELS_CHECK = re.compile(
    r"missing \w+ file|missing (file|composition)|unreadable|must be set together|edge at|covers? everything"
    r"|allow_network item|allow_folders|start must be|lower than|ends (after|before)|leaves the frame"
    r"|to keep (the whole text|caption .+) in the frame|px high|the time of the (text|scene)|only one of them"
    r"|not used with|fades are longer|cannot be used together|needs (both|a composition|the provider)|no logo file"
    r"|unknown brand|is a \w+, but|has no value|words must hold|the word|has no words|used twice|first part"
    r"|has no (color|font|size|duration) named|only a scene with a clip can go without it"
    r"|the overlap of|overlaps caption|not in the font|must be .+ of the file"
    r"|no scene has the name|have the same name|before the film|but the film ends at|Only a sound tied to a scene"
)


def _is(value: object, kind: str) -> bool:
    if isinstance(value, bool) and kind != "boolean":
        return False
    return isinstance(value, TYPES[kind]) and (kind != "integer" or float(value) == math.floor(value))


def _same(one: object, other: object) -> bool:
    return isinstance(one, bool) == isinstance(other, bool) and one == other


class Validator:
    """The part of JSON Schema that the kit uses. An unknown keyword is an error, so nothing stays unchecked."""

    def __init__(self, schema: dict[str, Any]) -> None:
        self.schema = schema

    def accepts(self, value: Any, schema: dict[str, Any] | None = None) -> bool:
        schema = self.schema if schema is None else schema
        rules = {key: rule for key, rule in schema.items() if key not in NOTES | FOR_VS_CODE | {"else"}}
        return all(self._meets(key, rule, value, schema) for key, rule in rules.items())

    def edges(self, path: tuple[Any, ...]) -> list[Any]:
        """Return the names that the field at the end of a path allows, and numbers around each of its limits."""
        schemas = [self.schema]
        for key in path:
            inner = [part for schema in schemas for part in self._open(schema)]
            schemas = [part["properties"][key] for part in inner if key in part.get("properties", {})]
            schemas += [items for part in inner if isinstance(items := part.get("items"), dict)]
            schemas += [part["items"][key] for part in inner if isinstance(part.get("items"), list)]
        found = [part for schema in schemas for part in self._open(schema)]
        limits = [part[name] for part in found for name in ("minimum", "maximum", "exclusiveMinimum") if name in part]
        around = [limit + step for limit in limits for step in (-1, -0.01, 0, 0.01, 1)]
        brand = BRAND_NAMES if any("brand" in part.get("pattern", "") for part in found) else ()
        return [*brand, *(name for part in found for name in part.get("enum", [])), *around]

    def _open(self, schema: dict[str, Any]) -> list[dict[str, Any]]:
        """Follow the reference and the choices of a schema."""
        if "$ref" in schema:
            return self._open(self.schema["definitions"][schema["$ref"].rpartition("/")[2]])
        return [schema, *(part for choice in schema.get("anyOf", []) for part in self._open(choice))]

    def _meets(self, key: str, rule: Any, value: Any, schema: dict[str, Any]) -> bool:
        match key:
            case "$ref":
                return self.accepts(value, self.schema["definitions"][rule.rpartition("/")[2]])
            case "type":
                return any(_is(value, kind) for kind in ([rule] if isinstance(rule, str) else rule))
            case "enum":
                return any(_same(value, choice) for choice in rule)
            case "anyOf":
                return any(self.accepts(value, choice) for choice in rule)
            case "if":
                return self.accepts(value, rule) or self.accepts(value, schema["else"])
            case "minimum" | "maximum" | "exclusiveMinimum":
                return not _is(value, "number") or self._in_range(key, rule, value)
            case "pattern" | "minLength":
                return not isinstance(value, str) or self._is_text(key, rule, value)
            case "items" | "minItems" | "maxItems":
                return not isinstance(value, list) or self._is_list(key, rule, value)
            case "properties" | "required" | "additionalProperties":
                return not isinstance(value, dict) or self._is_object(key, rule, value, schema)
        raise AssertionError(f"the test does not know the keyword {key}")

    def _in_range(self, key: str, rule: float, value: float) -> bool:
        return value <= rule if key == "maximum" else value > rule or (key == "minimum" and value == rule)

    def _is_text(self, key: str, rule: Any, value: str) -> bool:
        return len(value) >= rule if key == "minLength" else re.search(rule, value) is not None

    def _is_list(self, key: str, rule: Any, value: list[Any]) -> bool:
        if key == "items":
            rules = rule if isinstance(rule, list) else [rule] * len(value)
            return all(self.accepts(item, own) for item, own in zip(value, rules, strict=False))
        return bool(len(value) >= rule if key == "minItems" else len(value) <= rule)

    def _is_object(self, key: str, rule: Any, value: dict[str, Any], schema: dict[str, Any]) -> bool:
        if key == "properties":
            return all(self.accepts(value[name], own) for name, own in rule.items() if name in value)
        return set(rule) <= set(value) if key == "required" else set(value) <= set(schema["properties"])


def _places(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    """Yield the way to every value inside a document."""
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, item in items:
        yield (*path, key)
        yield from _places(item, (*path, key))


def _changes(document: dict[str, Any], validator: Validator) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield the document with one change each: another value, a missing field and an unknown field."""
    for *way, last in _places(document):
        for value in (*VALUES, *validator.edges((*way, last)), KeyError, NameError):
            changed = copy.deepcopy(document)
            owner = changed
            for key in way:
                owner = owner[key]
            if value is KeyError and isinstance(owner, dict):
                del owner[last]
            elif value is NameError and isinstance(owner, dict):
                owner["colour"] = 1
            elif not isinstance(value, type):
                owner[last] = value
            yield f"{'.'.join(map(str, (*way, last)))} = {value!r}", changed


class AgreementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(mock.patch("reelskit.film.clips._missing_programs", return_value=["ffmpeg"]))
        self.enterContext(mock.patch("reelskit.film.soundtrack._length", return_value=10_000))
        self.enterContext(mock.patch("reelskit.schema.get_type_hints", functools.cache(get_type_hints)))
        for name in ("reel/page.html", "score.py", "main.ttf", "logo.png", "walk.mp4", "song.wav", "shared/a.txt"):
            touch(self.root / name)
        touch(self.root / "captions.json", json.dumps(CAPTIONS).encode())
        look = {
            "paper": {"$type": "color", "$value": "#FFFFFF"},
            "headline": {"$type": "dimension", "$value": {"value": 80, "unit": "px"}},
            "fade": {"$type": "duration", "$value": {"value": 0.2, "unit": "s"}},
        }
        touch(self.root / "work/assets/brand/theme.json", json.dumps(look).encode())

    def _film_problems(self, document: dict[str, Any]) -> list[str]:
        """Check a text film like ``reels check``, without a file for each of the many changes."""
        written = json.dumps(document)
        shapes = [ratio for name, ratio in RATIOS.items() if f'"{name}"' in written]
        try:
            specs = [FilmSpec.from_dict(theme.apply(document, self.root), ratio=shape) for shape in (None, *shapes)]
            get_provider(specs[0].provider)
        except SpecError as error:
            return error.problems
        except ValueError as error:
            return [str(error)]
        return [problem for spec in specs for problem in validate_film(spec, self.root)]

    def _problems(self, file: str, document: dict[str, Any]) -> list[str]:
        if file == "reel.json":
            return validate_config(document) or margin_problems(document)
        if file == "film.json":
            return self._film_problems(document)
        path = self.root / "reel" / "data" / file
        path.write_text(json.dumps(document), encoding="utf-8")
        if file != "timeline.json":
            return check_project(path.parents[1])
        try:
            load_sequence(path)
        except SpecError as error:
            return error.problems
        return []

    def _differences(self, file: str, document: dict[str, Any]) -> Iterator[str]:
        validator = Validator(build_schema(file))
        for name, changed in _changes(document, validator):
            problems, accepted = self._problems(file, changed), validator.accepts(changed)
            if not problems and not accepted:
                yield f"{name}: only the schema refuses it"
            elif problems and accepted and not any(map(LEFT_TO_REELS_CHECK.search, problems)):
                yield f"{name}: only Python refuses it: {problems}"

    def test_the_schema_and_python_agree_about_every_single_change(self) -> None:
        touch(self.root / "reel" / "data" / "reel.json", json.dumps(REEL).encode())
        for number, (file, document) in enumerate(DOCUMENTS):
            with self.subTest(file, document=number):
                self.assertEqual(self._problems(file, document), [])
                self.assertTrue(Validator(build_schema(file)).accepts(document))
                self.assertEqual("\n".join(self._differences(file, document)), "")
                (self.root / "reel" / "data" / "motion.json").unlink(missing_ok=True)

    def test_the_address_of_the_schema_is_no_field_of_the_film_but_a_deeper_one_is_an_error(self) -> None:
        touch(self.root / "reel" / "data" / "reel.json", json.dumps(REEL).encode())
        for file, document in DOCUMENTS:
            with self.subTest(file):
                known = {"$schema": address(file)} | document
                self.assertEqual(self._problems(file, known), [])
                self.assertTrue(Validator(build_schema(file)).accepts(known))
                (self.root / "reel" / "data" / "motion.json").unlink(missing_ok=True)
        deeper = FILM | {"scenes": [SCENE | {"$schema": address("film.json")}]}
        self.assertEqual(self._problems("film.json", deeper), ["film.json: scenes item 1: unknown fields: $schema"])
        self.assertFalse(Validator(build_schema("film.json")).accepts(deeper))

    def test_the_address_of_the_schema_is_not_an_asset_of_the_film(self) -> None:
        film = {"$schema": "assets/look.png"} | MIXED
        found = used_assets(touch(self.root / "reel/data/film.json", json.dumps(film).encode()), self.root)
        self.assertIn("song.wav", str(found))
        self.assertNotIn("look.png", str(found))


def _described(schema: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield every field of a schema with its rule."""
    yield from schema["properties"].items()
    for name, definition in schema["definitions"].items():
        yield from ((f"{name}.{field}", rule) for field, rule in definition["properties"].items())


class ContentTests(unittest.TestCase):
    def test_every_field_says_what_it_is_for_or_where_to_read_about_it(self) -> None:
        for file in FILES:
            for name, rule in _described(build_schema(file)):
                with self.subTest(file, field=name):
                    self.assertGreater(len(rule["description"]), 10)
                    self.assertEqual(len(rule.get("enumDescriptions", rule.get("enum", ()))), len(rule.get("enum", ())))

    def test_a_default_is_a_value_that_the_field_allows(self) -> None:
        for file in FILES:
            schema = build_schema(file)
            for name, rule in _described(schema):
                if "default" in rule:
                    with self.subTest(file, field=name):
                        self.assertTrue(Validator(schema).accepts(rule["default"], rule))

    def test_every_link_leads_to_a_file_of_the_repository(self) -> None:
        self.assertTrue((ROOT / DOCS.partition("/blob/master/")[2]).is_file())

    def test_the_project_page_publishes_the_schemas_at_their_addresses(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        published = re.search(r"schema --out (site/\S+)", workflow)
        assert published is not None
        for file in FILES:
            folder = address(file).removeprefix("https://zawstudiodev.github.io/zawstudioReelsKit/").rpartition("/")[0]
            self.assertEqual(published[1], f"site/{folder}")
            self.assertRegex(folder, r"/v\d+$")


if __name__ == "__main__":
    unittest.main()
