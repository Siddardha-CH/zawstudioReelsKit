import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.cli.app import main
from reelskit.film.spec import load_spec
from reelskit.motion import spec as motion
from reelskit.project import assets, captions, config, theme
from reelskit.project.design_tokens import EXTENSION, Token, read_tokens
from reelskit.project.scaffold import scaffold
from reelskit.project.workspace import THEME
from reelskit.schema import SpecError
from reelskit.standards import NEAR_COLOR_DISTANCE, NEAR_COLOR_STEPS
from support import ROOT, scene, tiny_font, touch

FONT_FILE = "work/assets/fonts/Zażółć Bold.ttf"
LOGO_FILE = "work/assets/brand/logo.png"
BRAND: dict[str, Any] = {
    "$description": "Look of the brand",
    "color": {
        "$type": "color",
        "accent": {"$value": {"colorSpace": "srgb", "components": [1, 0.2314, 0.1882]}},
        "paper": {"$value": "#f3ead7"},
        "title": {"$value": "{color.accent}"},
        "shade": {"$value": "#00000080"},
    },
    "font": {
        "$type": "fontFamily",
        "title": {"$value": ["Archivo Black", "sans-serif"], "$extensions": {EXTENSION: {"file": FONT_FILE}}},
        "body": {"$value": "Inter"},
    },
    "size": {"title": {"$type": "dimension", "$value": {"value": 7.5, "unit": "rem"}}},
    "motion": {"enter": {"$type": "duration", "$value": {"value": 300, "unit": "ms"}}},
    "logo": {"$extensions": {EXTENSION: {"file": LOGO_FILE}}},
}


def values(data: dict[str, Any]) -> dict[str, object]:
    return {token.name: token.value for token in read_tokens(data, "theme.json")[0]}


def color(value: object) -> dict[str, Any]:
    return {"accent": {"$type": "color", "$value": value}}


class ReaderTests(unittest.TestCase):
    def assert_problems(self, data: dict[str, Any], *parts: str) -> None:
        with self.assertRaises(SpecError) as raised:
            read_tokens(data, "theme.json")
        self.assertEqual(len(raised.exception.problems), len(parts), raised.exception.problems)
        for problem, part in zip(raised.exception.problems, parts, strict=True):
            self.assertTrue(problem.startswith("theme.json: "), problem)
            self.assertIn(part, problem)

    def test_each_type_gets_one_form(self) -> None:
        tokens, notes = read_tokens(BRAND, "theme.json")
        self.assertEqual(
            tokens,
            (
                Token("color.accent", "color", "#FF3B30"),
                Token("color.paper", "color", "#F3EAD7"),
                Token("color.title", "color", "#FF3B30"),
                Token("color.shade", "color", "#00000080"),
                Token("font.title", "fontFamily", ("Archivo Black", "sans-serif"), FONT_FILE),
                Token("font.body", "fontFamily", ("Inter",)),
                Token("size.title", "dimension", 120),
                Token("motion.enter", "duration", 0.3),
                Token("logo", "file", file=LOGO_FILE),
            ),
        )
        self.assertEqual(notes, ())

    def test_drafts_write_measures_as_text(self) -> None:
        for kind, text, expected in (
            ("dimension", "96px", 96),
            ("dimension", "1.5rem", 24),
            ("duration", "200ms", 0.2),
            ("duration", ".5s", 0.5),
        ):
            with self.subTest(text=text):
                self.assertEqual(values({"a": {"$type": kind, "$value": text}}), {"a": expected})

    def test_colors_are_read_from_every_form(self) -> None:
        display = {"colorSpace": "display-p3", "components": [1, 0, 0], "hex": "#ff3b30"}
        for value, expected in (
            ("#abc", "#AABBCC"),
            ("#abcf", "#AABBCC"),
            ("#aabbcc80", "#AABBCC80"),
            ({"colorSpace": "srgb", "components": [0, "none", 1]}, "#0000FF"),
            ({"colorSpace": "srgb", "components": [0, 0, 1], "alpha": 0.5}, "#0000FF80"),
            (display, "#FF3B30"),
            (display | {"alpha": 0}, "#FF3B3000"),
        ):
            with self.subTest(value=value):
                self.assertEqual(values(color(value)), {"accent": expected})

    def test_wrong_values_say_what_to_write(self) -> None:
        srgb = {"colorSpace": "srgb", "components": [0, 0, 1]}
        for kind, value, part in (
            ("color", "red", '"#FF3B30"'),
            ("color", "#12345", '"#FF3B30"'),
            ("color", None, '"#FF3B30"'),
            ("color", srgb | {"components": [255, 0, 0]}, "three numbers from 0 to 1"),
            ("color", srgb | {"components": [0, 0]}, "three numbers from 0 to 1"),
            ("color", srgb | {"components": "0 0 1"}, "three numbers from 0 to 1"),
            ("color", srgb | {"alpha": 2}, "alpha must be a number from 0 to 1"),
            ("color", {"colorSpace": "oklch", "components": [0.6, 0.2, 30]}, 'oklch needs "hex"'),
            ("dimension", 96, "with the unit px or rem"),
            ("dimension", "2em", "with the unit px or rem"),
            ("dimension", {"value": True, "unit": "px"}, "with the unit px or rem"),
            ("duration", {"value": 1, "unit": "min"}, "with the unit ms or s"),
            ("number", "1", "must be a number"),
            ("fontFamily", [], "a list of font names"),
            ("fontFamily", "Inter, sans-serif", "a list of font names"),
            ("fontFamily", ["{font.base}", "serif"], "a list of font names"),
        ):
            with self.subTest(kind=kind, value=value):
                self.assert_problems({"a": {"$type": kind, "$value": value}}, part)

    def test_type_comes_from_the_token_the_target_or_the_nearest_group(self) -> None:
        data = {
            "$type": "number",
            "near": {"$type": "dimension", "gap": {"$value": "8px"}, "ratio": {"$type": "number", "$value": 2}},
            "far": {"deep": {"$value": 3}, "alias": {"$value": "{near.gap}"}},
        }
        kinds = {token.name: token.kind for token in read_tokens(data, "theme.json")[0]}
        expected = {"near.gap": "dimension", "near.ratio": "number", "far.deep": "number", "far.alias": "dimension"}
        self.assertEqual(kinds, expected)
        self.assert_problems({"a": {"$value": "#FFFFFF"}}, 'a: has no type, add "$type"')
        self.assert_problems({"a": {"$type": ["color"], "$value": "#FFFFFF"}}, "$type must be text", "has no type")

    def test_aliases_are_followed_and_a_loop_is_named(self) -> None:
        chain = {"a": {"$value": "{b}"}, "b": {"$value": "{c}"}, "c": {"$type": "number", "$value": 4}}
        self.assertEqual(values(chain), {"a": 4, "b": 4, "c": 4})
        loop = {"$type": "color", "a": {"$value": "{b}"}, "b": {"$value": "{c}"}, "c": {"$value": "{b}"}}
        self.assert_problems(loop, "b -> c -> b", "b -> c -> b", "c -> b -> c")
        self.assert_problems(color("{accent}"), "the aliases form a loop: accent -> accent")
        self.assert_problems(BRAND | color("{color.acent}"), "is not a token, did you mean {color.accent}?")

    def test_alias_takes_the_font_file_of_its_target(self) -> None:
        tokens = theme.Theme(*read_tokens(BRAND | {"text": {"$value": "{font.title}"}}, "")).tokens
        self.assertEqual(tokens[-1], Token("text", "fontFamily", ("Archivo Black", "sans-serif"), FONT_FILE))

    def test_group_with_a_root_token(self) -> None:
        accent = {"$root": {"$value": "#FF3B30"}, "light": {"$value": "#FF8A80"}}
        data = {"color": {"$type": "color", "accent": accent, "title": {"$value": "{color.accent.$root}"}}}
        expected = {"color.accent": "#FF3B30", "color.accent.light": "#FF8A80", "color.title": "#FF3B30"}
        self.assertEqual(values(data), expected)
        data["color"]["title"] = {"$value": "{color.accent}"}
        self.assert_problems(data, "{color.accent} is a group, write {color.accent.$root}")

    def test_wrong_structure_is_explained(self) -> None:
        white = {"$type": "color", "$value": "#FFFFFF"}
        self.assert_problems({"a": white | {"b": white}}, "a has a $value and holds b, move its value to $root")
        self.assert_problems({"a": white, "b": "#FFFFFF"}, "b is not a token")
        self.assert_problems({"a": white, "b.c": white}, "b.c: a name cannot have a dot")
        self.assert_problems({"a": {"value": "#FFF", "type": "color"}}, 'have "value" and "type" without $')
        self.assert_problems({"$value": 1, "a": white}, "the file has a $value and holds a")
        for empty in ({}, {"color": {"$type": "color"}}):
            with self.subTest(empty=empty):
                self.assert_problems(empty, "Design Tokens (DTCG) format")

    def test_file_with_nothing_to_use_names_what_it_has(self) -> None:
        nothing = "Design Tokens (DTCG) format"
        for kind, part in (
            ("shadow", "the type shadow, which reels does not use: a"),
            ("Color", "the type Color (did you mean color?), which reels does not use: a"),
            ("font-family", "the type font-family (did you mean fontFamily?)"),
            ("fontWeight", "the type fontWeight, which"),
        ):
            with self.subTest(kind=kind):
                self.assert_problems({"a": {"$type": kind, "$value": "#FFFFFF"}}, nothing, part)
        self.assert_problems({"big": {"$extends": "{color}"}}, nothing, "big: $extends is not supported")

    def test_wrong_json_types_name_the_token(self) -> None:
        for template, place in (
            ('{"a": {"$type": ?, "$value": "#FFF"}}', "a: $type must be text"),
            ('{"$type": ?, "a": {"$value": "#FFF"}}', "the file: $type must be text"),
            (
                '{"a": {"$type": "color", "$value": "#FFF"}, "b": {"$type": ?, "$value": "{a}"}}',
                "b: $type must be text",
            ),
            ('{"a": {"$type": "color", "$value": ?}}', "a: "),
            ('{"a": {"$type": "color", "$value": {"colorSpace": ?, "components": [0, 0, 0]}}}', "a: "),
            ('{"a": {"$type": "color", "$value": {"colorSpace": "srgb", "components": ?}}}', "a: components must be"),
            ('{"a": {"$type": "color", "$value": {"colorSpace": "srgb", "components": [0, 0, ?]}}}', "a: components"),
            ('{"a": {"$type": "color", "$value": {"colorSpace": "srgb", "alpha": ?}}}', "a: alpha must be"),
            ('{"a": {"$type": "color", "$value": {"colorSpace": "oklch", "hex": ?}}}', "a: reels reads only srgb"),
            ('{"a": {"$type": "dimension", "$value": {"value": 1, "unit": ?}}}', "with the unit px or rem"),
            ('{"a": {"$type": "dimension", "$value": {"value": ?, "unit": "px"}}}', "with the unit px or rem"),
            ('{"a": {"$type": "duration", "$value": {"value": 1, "unit": ?}}}', "with the unit ms or s"),
            ('{"a": {"$type": "number", "$value": ?}}', "a: must be a number"),
            ('{"a": {"$type": "fontFamily", "$value": [?]}}', "a: must be a font name"),
            ('{"a": {"$extensions": {"dev.zawstudio.reelskit": {"file": ?}}}}', 'must be an object with "file"'),
            ('{"a": {"$extensions": {"dev.zawstudio.reelskit": ?}}}', 'must be an object with "file"'),
            ('{"a": ?}', "is not a token"),
        ):
            for wrong in ('["px"]', '{"px": 1}', "true"):
                with self.subTest(template=template, wrong=wrong):
                    with self.assertRaises(SpecError) as raised:
                        read_tokens(json.loads(template.replace("?", wrong)), "theme.json")
                    self.assertIn(place, raised.exception.problems[0])

    def test_other_types_and_references_are_skipped_with_a_note(self) -> None:
        extra = {"card": {"$type": "shadow", "$value": {}}, "big": {"$extends": "{color}"}}
        tokens, notes = read_tokens(BRAND | extra, "theme.json")
        self.assertEqual(tokens, read_tokens(BRAND, "theme.json")[0])
        self.assertEqual(len(notes), 2)
        self.assertIn("big: $extends is not supported", notes[0])
        self.assertIn("shadow, which reels does not use: card", notes[1])

    def test_files_stay_in_the_repository_and_fit_both_engines(self) -> None:
        def token(file: object, **changes: Any) -> dict[str, Any]:
            return {"a": {"$extensions": {EXTENSION: {"file": file}, "com.example": 1}} | changes}

        self.assertEqual(read_tokens(token("a\\logo.png"), "")[0], (Token("a", "file", file="a/logo.png"),))
        self.assert_problems(token("../logo.png"), "asset path is not allowed")
        self.assert_problems(token("C:/logo.png"), "asset path is not allowed")
        self.assert_problems(token(3), 'must be an object with "file"')
        font = {"$type": "fontFamily", "$value": "Inter"}
        self.assert_problems(token("a/Inter.woff2", **font), "must be a TTF or OTF file")

    def test_path_of_a_file_as_a_value_is_refused_with_the_right_form(self) -> None:
        own = {"$extensions": {EXTENSION: {"file": LOGO_FILE}}}
        form = (
            'logo: a file has no $value, write "$extensions": {"dev.zawstudio.reelskit": {"file": "work/assets/..."}}'
        )
        for data in (
            {"logo": {"$type": "file", "$value": "logo.png"}},
            {"logo": {"$type": "file", "$value": "logo.png"} | own},
            {"brand": {"$type": "file", "logo": {"$value": "logo.png"}}},
            BRAND | {"logo": {"$type": "file", "$value": "{font.title}"}},
        ):
            with self.subTest(data=data):
                self.assert_problems(data, form)
        tokens, notes = read_tokens({"logo": {"$type": "file"} | own}, "theme.json")
        self.assertEqual((tokens, notes), ((Token("logo", "file", file=LOGO_FILE),), ()))


class DocumentationTests(unittest.TestCase):
    def test_example_gives_the_names_in_the_table(self) -> None:
        section = (
            (ROOT / "docs/architecture/09-store-assets.md").read_text(encoding="utf-8").partition("# Brand theme")[2]
        )
        example = json.loads(section.partition("```json")[2].partition("```")[0])
        rows = theme.Theme(*read_tokens(example, "example")).rows()
        names = {
            "--brand-accent": "brand.accent",
            "--brand-font-title": "brand.title",
            "--brand-size-title": "brand.title",
            "--brand-size-radius": "brand.radius",
            "--brand-motion-enter": "brand.enter",
            "--brand-logo": "brand.logo",
        }
        self.assertLessEqual(names.items(), {row[2]: row[0] for row in rows}.items())
        for variable in names:
            self.assertIn(f"var({variable})", section)


class ThemeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.root = Path.cwd()

    def write(self, name: str | Path, content: str | dict[str, Any]) -> Path:
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        return touch(self.root / name, text.encode())

    def write_brand(self, **changes: Any) -> None:
        self.write(THEME, BRAND | changes)
        touch(self.root / FONT_FILE, tiny_font("Hi"))
        touch(self.root / LOGO_FILE)


class FilmNameTests(ThemeTestCase):
    def film(self, **changes: Any) -> dict[str, Any]:
        data = {"duration_s": 3, "size": [1080, 1920], "background": "#101018", "font": "a.ttf"}
        return data | {"scenes": [scene()]} | changes

    def assert_problem(self, film: dict[str, Any], *parts: str) -> None:
        with self.assertRaises(SpecError) as raised:
            theme.apply(film, self.root)
        self.assertEqual(len(raised.exception.problems), 1)
        for part in parts:
            self.assertIn(part, raised.exception.problems[0])

    def test_names_become_values_in_every_place(self) -> None:
        self.write_brand()
        words = scene(size="brand.title", color="brand.color.accent", fade_s="brand.enter", font="brand.font.title")
        words["boxes"] = [{"x": 0, "y": 0, "w": 9, "h": 9, "color": "brand.paper"}]
        film = self.film(background="brand.paper", font="brand.title", logo="brand.logo", scenes=[words])
        spec = load_spec(self.write("film.json", film))
        self.assertEqual((spec.background, spec.font, spec.logo), ("#F3EAD7", FONT_FILE, LOGO_FILE))
        first = spec.scenes[0]
        self.assertEqual((first.size, first.color, first.fade_s, first.font), (120, "#FF3B30", 0.3, FONT_FILE))
        self.assertEqual(first.boxes[0].color, "#F3EAD7")

    def test_size_becomes_a_whole_number_and_stays_exact_in_a_page(self) -> None:
        for kind, written, size, page in (
            ("dimension", "6.4rem", 102, "102.4px"),
            ("dimension", {"value": 96.6, "unit": "px"}, 97, "96.6px"),
            ("number", 71.8, 72, "71.8"),
        ):
            with self.subTest(written=written):
                self.write_brand(size={"small": {"$type": kind, "$value": written}})
                film = self.film(font="brand.title", scenes=[scene(size="brand.small", fade_s="brand.enter")])
                found = load_spec(self.write("film.json", film)).scenes[0]
                self.assertEqual((found.size, found.fade_s), (size, 0.3))
                self.assertEqual(theme.load(self.root).variables()["--brand-size-small"], page)

    def test_texts_and_captions_of_a_film_take_names(self) -> None:
        self.write_brand()
        words = {"text": "Hi", "size": 90, "y": 900, "font": "brand.title", "color": "brand.accent"}
        captions = {"file": "captions.json", "color": "brand.paper", "box_color": "brand.accent"}
        captions |= {"font": "brand.title", "size": "brand.title"}
        film = self.film(font="brand.title", scenes=[{"start": 0, "end": 2, "texts": [words]}], captions=captions)
        spec = load_spec(self.write("film.json", film))
        block = spec.scenes[0].texts[0]
        self.assertEqual((block.font, block.color), (FONT_FILE, "#FF3B30"))
        shown = spec.captions
        assert shown is not None
        self.assertEqual((shown.color, shown.box_color, shown.font, shown.size), ("#F3EAD7", "#FF3B30", FONT_FILE, 120))

    def test_field_that_does_not_exist_yet_needs_no_code(self) -> None:
        self.write_brand()
        captions = {"box_color": "brand.accent", "font": "brand.title", "size": "brand.title", "file": "brand.srt"}
        shown = theme.apply({"captions": captions}, self.root)["captions"]
        self.assertEqual(shown, {"box_color": "#FF3B30", "font": FONT_FILE, "size": 120, "file": "brand.srt"})

    def test_space_around_a_clip_takes_the_colors_of_the_brand(self) -> None:
        self.write_brand()
        look = theme.load(self.root)
        clip = {"file": "a.mp4", "fit": "contain", "fill": "gradient"}
        for given, colors, files in (
            ({}, ("#FF3B30", "#F3EAD7"), [THEME.as_posix()]),
            ({"fill_color": "brand.paper"}, ("#F3EAD7", "#FF3B30"), [THEME.as_posix()]),
            ({"fill_color": "#000000", "fill_end_color": "#111111"}, ("#000000", "#111111"), []),
        ):
            with self.subTest(given):
                film = self.film(scenes=[scene(clip=clip | given)])
                shown = load_spec(self.write("film.json", film)).scenes[0].clip
                assert shown is not None
                self.assertEqual((shown.fill_color, shown.fill_end_color), colors)
                self.assertEqual(list(dict.fromkeys(theme.film_files(film, self.root, look))), files)

    def test_space_around_a_clip_without_a_theme_takes_the_background_of_the_film(self) -> None:
        clip = {"file": "a.mp4", "fit": "contain", "fill": "color"}
        film = self.film(scenes=[scene(clip=clip)])
        self.assertEqual(theme.apply(film, self.root)["scenes"][0]["clip"], clip | {"fill_color": "#101018"})
        self.assertEqual(theme.film_files(film, self.root, theme.load(self.root)), [])

    def test_other_values_stay(self) -> None:
        self.write_brand()
        touch(self.root / "brand.ttf")
        film = self.film(font="brand.ttf", scenes=[scene(text="brand.accent", color="#FF3B30")])
        self.assertEqual(theme.apply(film, self.root), film)

    def test_wrong_name_gets_the_closest_one(self) -> None:
        self.write_brand()
        self.assert_problem(self.film(background="brand.acent"), "film.json: background", "did you mean brand.accent?")
        self.assert_problem(self.film(background="brand.Color.Paper"), "did you mean brand.color.paper?")
        self.assert_problem(
            self.film(background="brand.x"), "no color named brand.x, it has: brand.accent, brand.paper"
        )
        self.assert_problem(self.film(background="brand."), "no color named brand.,")
        self.assert_problem(self.film(logo="brand.accent"), "no logo file named brand.accent, it has: brand.logo")
        self.assert_problem(self.film(scenes=[scene(), scene(size="brand.enter")]), "scenes item 2: size")

    def test_name_of_two_colors_must_be_full(self) -> None:
        self.write_brand(dark={"$type": "color", "paper": {"$value": "#101418"}})
        self.assert_problem(self.film(background="brand.paper"), "brand.color.paper or brand.dark.paper")
        film = theme.apply(self.film(background="brand.dark.paper"), self.root)
        self.assertEqual(film["background"], "#101418")

    def test_value_that_the_text_engine_cannot_draw_is_refused(self) -> None:
        self.write_brand()
        self.assert_problem(self.film(background="brand.shade"), "transparent (#00000080)")
        self.assert_problem(self.film(font="brand.body"), "no font file, add one", THEME.as_posix())

    def test_film_without_a_theme(self) -> None:
        film = self.film()
        self.assertEqual(theme.apply(film, self.root), film)
        self.assertEqual(theme.page_script(self.root), "")
        self.assertEqual(theme.problems(self.root), [])
        self.assert_problem(self.film(background="brand.paper"), "needs work/assets/brand/theme.json", "theme import")


class FilmPageTests(ThemeTestCase):
    def test_page_gets_a_variable_for_every_value(self) -> None:
        self.write_brand()
        self.assertEqual(
            theme.load(self.root).variables(),
            {
                "--brand-accent": "#FF3B30",
                "--brand-paper": "#F3EAD7",
                "--brand-title": "#FF3B30",
                "--brand-shade": "#00000080",
                "--brand-color-accent": "#FF3B30",
                "--brand-color-paper": "#F3EAD7",
                "--brand-color-title": "#FF3B30",
                "--brand-color-shade": "#00000080",
                "--brand-font-title": '"brand.font.title", "Archivo Black", sans-serif',
                "--brand-font-body": '"Inter"',
                "--brand-size-title": "120px",
                "--brand-motion-enter": "0.3s",
                "--brand-logo": 'url("/work/assets/brand/logo.png")',
            },
        )

    def test_script_loads_the_font_file(self) -> None:
        self.write_brand()
        script = theme.page_script(self.root)
        self.assertIn(r"font-family: \"brand.font.title\"; src: url(\"/work/assets/fonts/Za%C5%BC", script)
        self.assertEqual(script.count("@font-face"), 1)

    def test_text_from_the_theme_cannot_leave_its_value(self) -> None:
        odd = {"$type": "fontFamily", "$value": 'A"; ] </style>\\'}
        self.write(THEME, {"font": {"od d!": odd}})
        self.assertEqual(theme.load(self.root).variables(), {"--brand-font-od-d-": r'"A\22 ; ] </style>\5c "'})

    def test_two_groups_with_one_color_name_have_no_short_variable(self) -> None:
        self.write_brand(dark={"$type": "color", "paper": {"$value": "#101418"}})
        names = theme.load(self.root).variables()
        self.assertNotIn("--brand-paper", names)
        self.assertEqual(names["--brand-dark-paper"], "#101418")

    def test_short_variable_never_hides_another_token(self) -> None:
        colors = BRAND["color"] | {"logo": {"$value": "#0000FF"}, "a b": {"$value": "#111111"}}
        self.write_brand(color=colors, dark={"$type": "color", "a-b": {"$value": "#222222"}})
        brand = theme.load(self.root)
        shown = {(name, kind): variable for name, kind, variable, _ in brand.rows()}
        self.assertEqual(shown["brand.logo", "file"], "--brand-logo")
        self.assertEqual(shown["brand.logo", "color"], "--brand-color-logo")
        self.assertEqual(shown["brand.a b", "color"], "--brand-color-a-b")
        self.assertEqual(shown["brand.accent", "color"], "--brand-accent")
        variables = brand.variables()
        self.assertEqual(variables["--brand-logo"], 'url("/work/assets/brand/logo.png")')
        self.assertEqual((variables["--brand-color-logo"], variables["--brand-dark-a-b"]), ("#0000FF", "#222222"))
        self.assertNotIn("--brand-a-b", variables)
        self.assertEqual(len(set(shown.values())), len(shown))
        self.assertEqual(brand.shared_variables(), [])

    def test_two_values_with_one_variable_are_named(self) -> None:
        both = "color.a b and color.a-b have the same CSS variable --brand-color-a-b, rename one of them"
        colors = {"$type": "color", "a b": {"$value": "#111111"}, "a-b": {"$value": "#222222"}}
        self.write(THEME, {"color": colors})
        self.assertEqual(theme.load(self.root).shared_variables(), [f"theme.json: {both}"])
        self.write(THEME, {"color": colors | {"a-b": {"$value": "{color.a b}"}}})
        self.assertEqual(theme.load(self.root).shared_variables(), [])

    def test_broken_theme_stops_an_animated_film(self) -> None:
        self.write(THEME, color("{accent}"))
        found = motion.problems(motion.MotionSpec("film/index.html", 3), self.root)
        self.assertIn("theme.json: accent: the aliases form a loop: accent -> accent", found)


class CheckTests(ThemeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = scaffold(self.root / "work/projects", "reel")

    def notes(self) -> list[str]:
        return [note for note in config.warnings(self.project) if "brand" in note]

    def test_limit_is_one_step_that_a_person_can_see(self) -> None:
        self.assertEqual(NEAR_COLOR_DISTANCE, 0.02)
        for first, second, near in (
            ("#FF3B30", "#FF3A30", True),
            ("#FF3B30", "#FF4530", True),
            ("#FF3B30", "#FF5030", False),
            ("#FF3B30", "#E53935", False),
            ("#FFFFFF", "#FAFAFA", True),
            ("#FFFFFF", "#F3EAD7", False),
            ("#2F6FED", "#2447E6", False),
            ("#000000", "#FFFFFF", False),
        ):
            with self.subTest(first=first, second=second):
                self.assertEqual(theme.color_distance(first, second) <= NEAR_COLOR_DISTANCE, near)
        self.assertEqual(theme.color_distance("#FF3B30", "#FF3B30"), 0)
        self.assertAlmostEqual(theme.color_distance("#000000", "#FFFFFF"), 1, places=3)

    def test_steps_next_to_black_are_near(self) -> None:
        self.assertEqual(NEAR_COLOR_STEPS, 3)
        for first, second, near in (
            ("#000000", "#010101", True),
            ("#000000", "#030003", True),
            ("#000000", "#040000", False),
            ("#000000", "#101010", False),
            ("#FF3B30", "#FF3A30", True),
            ("#FF3B30", "#FF5030", False),
        ):
            with self.subTest(first=first, second=second):
                self.assertEqual(theme.is_near(first, second), near)
                self.assertEqual(theme.is_near(second, first), near)

    def test_near_color_is_found_next_to_another_dark_color(self) -> None:
        self.write(THEME, {"$type": "color", "ink": {"$value": "#000000"}, "night": {"$value": "#050505"}})
        self.write("work/projects/reel/film/style.css", "a { color: #010101; fill: #000; top: #040404 }")
        near = "is almost the brand color"
        self.assertEqual(
            theme.notes(self.project, self.root),
            [
                f"film/style.css: #010101 {near} #000000 (brand.ink), use that color",
                f"film/style.css: #040404 {near} #050505 (brand.night), use that color",
            ],
        )

    def test_near_colors_are_found_in_every_file_of_the_project(self) -> None:
        self.write_brand()
        folder = Path("work/projects/reel")
        self.write(folder / "film/style.css", "a { color: #FF3A30; background: #FF3B30; fill: #14120F }")
        self.write(folder / "film/index.html", '<b style="color:#ff3a30cc">')
        self.write(folder / "film/film.js", "const red = ['#f33', '#FF3A301', '&#1234;'];")
        self.write(folder / "film/node_modules/a/a.css", "a { color: #FF3A30 }")
        self.write(folder / "film/.cache/a.css", "a { color: #FF3A30 }")
        (self.root / folder / "film/folder.css").mkdir()
        self.write(folder / "data/film.json", {"color": "#FF3A30"})
        places = {"film/style.css": "#FF3A30", "film/index.html": "#ff3a30cc", "film/film.js": "#f33"}
        near = "is almost the brand color #FF3B30 (brand.accent), use that color"
        self.assertCountEqual(
            theme.notes(self.project, self.root),
            [f"{place}: {written} {near}" for place, written in (places | {"data/film.json": "#FF3A30"}).items()],
        )

    def test_check_warns_and_still_passes(self) -> None:
        self.write_brand()
        self.write("work/projects/reel/film/style.css", "a { color: #FF3A30; background: var(--brand-acent) }")
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(main(["check", str(self.project)]), 0)
        self.assertIn("[WARN] film/style.css: #FF3A30 is almost the brand color #FF3B30", errors.getvalue())
        self.assertIn("[WARN] film/style.css: --brand-acent has no value, did you mean", errors.getvalue())

    def test_variables_without_a_value(self) -> None:
        self.write_brand()
        folder = Path("work/projects/reel/film")
        self.write(
            folder / "style.css", ":root { --brand-own: red } a { color: var(--brand-own); top: var(--brand-y) }"
        )
        self.write(folder / "film.js", "root.style.setProperty('--brand-set', 1); css.getPropertyValue('--brand-z')")
        self.write(folder / "index.html", "<b style='left: var(--brand-set); fill: var(--brand-x, red)'>")
        advice = "has no value, add it to work/assets/brand/theme.json"
        expected = [f"film/film.js: --brand-z {advice}", f"film/style.css: --brand-y {advice}"]
        self.assertEqual(theme.notes(self.project, self.root), expected)

    def test_project_without_a_theme_is_told_which_variables_need_it(self) -> None:
        folder = Path("work/projects/reel/film")
        self.write(folder / "style.css", "a { color: var(--brand-accent); fill: #FF3A30 }")
        advice = "needs work/assets/brand/theme.json, add it or run `reels theme import <file>`"
        self.assertEqual(theme.notes(self.project, self.root), [f"film/style.css: --brand-accent {advice}"])

    def test_project_that_does_not_use_the_theme_gets_no_notes(self) -> None:
        self.assertEqual(theme.notes(self.project, self.root), [])
        folder = Path("work/projects/reel/film")
        self.write(folder / "style.css", ":root { --brand-own: red } @property --brand-turn { syntax: '<angle>' }")
        self.write(folder / "index.html", "<b style='color: var(--brand-own); rotate: var(--brand-turn)'>")
        self.write(folder / "film.js", "const css = 'fill: var(--brand-x, red); color: #FF3A30';")
        self.assertEqual(theme.notes(self.project, self.root), [])

    def test_wrong_type_in_the_theme_is_a_problem_of_the_check(self) -> None:
        for value in ({"$type": "dimension", "$value": {"value": 12, "unit": ["px"]}}, {"$type": ["color"]}):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.write(THEME, color("#FFFFFF") | {"b": {"$value": "{accent}"} | value})
                self.assertEqual(main(["check", str(self.project)]), 1)
                self.assertIn("[FAIL] theme.json: b: ", errors.getvalue())

    def test_two_tokens_with_one_variable_are_named_in_the_check(self) -> None:
        colors = {"$type": "color", "a b": {"$value": "#111111"}, "a-b": {"$value": "#222222"}}
        self.write(THEME, {"color": colors})
        self.assertIn("color.a b and color.a-b have the same CSS variable", "".join(self.notes()))

    def test_missing_files_of_the_theme_are_named(self) -> None:
        self.write(THEME, BRAND)
        self.assertEqual(
            theme.notes(self.project, self.root),
            [
                f"theme.json: missing file {FONT_FILE} of brand.title",
                f"theme.json: missing file {LOGO_FILE} of brand.logo",
            ],
        )

    def test_captions_are_compared_with_the_font_of_the_theme(self) -> None:
        self.write_brand()
        items, folder = [captions.Caption(0, 2, "Ho")], Path("work/projects/reel")
        touch(self.root / "own.ttf", tiny_font("o"))
        self.write(folder / "film/index.html", "<style>@font-face { font-family: Own; src: url(/own.ttf) }</style>")
        self.assertEqual(config.caption_notes(self.project, items), [])
        (self.root / folder / "data/motion.json").unlink()
        self.write(folder / "data/film.json", {"font": "brand.title"})
        self.assertIn(f"missing in {FONT_FILE}", "".join(config.caption_notes(self.project, items)))

    def test_theme_is_not_an_asset(self) -> None:
        self.write_brand()
        scanned = assets.scan(self.root / "work/assets")
        self.assertEqual([record.path for record in scanned.records], ["brand/logo.png", "fonts/Zażółć Bold.ttf"])


class ImportTests(ThemeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_import(self, data: str | dict[str, Any], *options: str) -> int:
        self.write("export.json", data)
        return main(["theme", "import", "export.json", *options])

    def test_import_shows_and_saves_the_values(self) -> None:
        shadow = {"card": {"$type": "shadow", "$value": {}}}
        self.assertEqual(self.run_import(BRAND | shadow), 0)
        self.assertEqual((self.root / THEME).read_bytes(), Path("export.json").read_bytes())
        shown = [" ".join(line.split()) for line in self.output.getvalue().splitlines()]
        self.assertIn("brand.accent color --brand-accent #FF3B30", shown)
        self.assertIn("brand.enter duration --brand-motion-enter 0.3s", shown)
        self.assertIn(f"brand.logo file --brand-logo {LOGO_FILE}", shown)
        self.assertIn("[OK] 9 values imported to work/assets/brand/theme.json", shown)
        for note in ("skipped the type shadow", f"missing file {LOGO_FILE}", "brand.body has no font file"):
            self.assertIn(note, self.errors.getvalue())

    def test_import_names_two_tokens_with_one_variable(self) -> None:
        colors = {"$type": "color", "a b": {"$value": "#111111"}, "a-b": {"$value": "#222222"}}
        self.assertEqual(self.run_import({"color": colors}), 0)
        self.assertIn("[WARN] theme.json: color.a b and color.a-b have the same", self.errors.getvalue())

    def test_export_of_an_older_draft_with_a_byte_order_mark(self) -> None:
        accent, gap = {"$type": "color", "$value": "#ff3b30"}, {"$type": "dimension", "$value": "16px"}
        export = {"color": {"accent": accent}, "gap": gap}
        self.assertEqual(self.run_import("\ufeff" + json.dumps(export)), 0, self.errors.getvalue())
        self.assertEqual(theme.load(self.root).variables()["--brand-accent"], "#FF3B30")

    def test_another_theme_is_replaced_only_on_request(self) -> None:
        self.assertEqual(self.run_import(BRAND), 0)
        self.assertEqual(self.run_import(BRAND), 0)
        self.assertEqual(self.run_import(color("#2563EB")), 2)
        self.assertIn("holds another theme, add --replace", self.errors.getvalue())
        self.assertEqual(theme.load(self.root).tokens[0].value, "#FF3B30")
        self.assertEqual(self.run_import(color("#2563EB"), "--replace"), 0)
        self.assertEqual(theme.load(self.root).tokens[0].value, "#2563EB")
        self.assertIn(f"the old theme had the file {LOGO_FILE} for brand.logo", self.errors.getvalue())

    def test_broken_theme_can_be_replaced(self) -> None:
        self.write(THEME, "{")
        self.assertEqual(self.run_import(BRAND, "--replace"), 0)
        self.assertEqual(theme.problems(self.root), [])

    def test_wrong_file_is_refused(self) -> None:
        for data, part in ((color("red"), "export.json: accent: must be a color"), ("[]", "must hold a JSON object")):
            with self.subTest(data=data):
                self.assertEqual(self.run_import(data), 1)
                self.assertIn(part, self.errors.getvalue())
        for path in ("nothing.json", "work"):
            with self.subTest(path=path):
                self.assertEqual(main(["theme", "import", path]), 2)
                self.assertIn(f"no such file: {path}", self.errors.getvalue())
        self.assertFalse((self.root / THEME).exists())


if __name__ == "__main__":
    unittest.main()
