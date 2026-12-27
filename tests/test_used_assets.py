import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.project.design_tokens import EXTENSION
from reelskit.project.used_assets import UsedAssets, linked_files, named_files, used_assets
from reelskit.project.workspace import THEME
from reelskit.schema import SpecError
from support import touch

PAGE = "reel/film/index.html"
LOOK = {
    "color": {"$type": "color", "title": {"$value": "#FF3B30"}},
    "font": {
        "$type": "fontFamily",
        "title": {"$value": "Archivo Black", "$extensions": {EXTENSION: {"file": "fonts/Title.ttf"}}},
        "body text": {"$value": "Inter", "$extensions": {EXTENSION: {"file": "fonts/Zażółć body.ttf"}}},
    },
    "logo": {"$extensions": {EXTENSION: {"file": "brand/logo.svg"}}},
}
LOOK_FILES = ("fonts/Title.ttf", "fonts/Zażółć body.ttf", "brand/logo.svg")


class UsedAssetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def write(self, path: str, text: str) -> Path:
        return touch(self.root / path, text.encode())

    def add(self, *paths: str) -> None:
        for path in paths:
            touch(self.root / path)

    def find(self, name: str, **fields: object) -> UsedAssets:
        return used_assets(self.write(f"reel/data/{name}", json.dumps(fields)), self.root)

    def files(self, name: str, **fields: object) -> list[str]:
        found = self.find(name, **fields)
        self.assertEqual(found.unresolved, [])
        return [file.as_posix() for file in found.files]

    def page_files(self, html: str, **files: str) -> list[str]:
        """Return the files that a page uses. The other files lie next to it."""
        self.write(PAGE, html)
        for name, text in files.items():
            self.write(f"reel/film/{name.replace('_', '.')}", text)
        return self.files("motion.json", page=PAGE)

    def test_clip_of_a_cut_list_stands_for_its_recordings(self) -> None:
        clip = "reel/video/cut-01.mp4"
        self.add("reel/video/talk.mp4", "clips/sea.mp4", clip)
        scenes = [{"clip": {"file": clip}}]
        self.assertEqual(self.files("film.json", scenes=scenes), [clip])
        names = ("video/talk.mp4", "clips/sea.mp4", "video/talk.mp4", "video/lost.mp4")
        cuts = [{"file": name, "from": 0, "to": 1} for name in names]
        self.write("reel/data/cuts.json", json.dumps({"cuts": cuts}))
        recordings = ["reel/video/talk.mp4", "clips/sea.mp4", "reel/video/lost.mp4"]
        with contextlib.chdir(self.root):
            self.assertEqual(self.files("film.json", scenes=scenes), recordings)
        self.write("reel/data/cuts.json", "broken")
        self.assertEqual(self.files("film.json", scenes=scenes), [clip])

    def test_every_text_field_of_film_json_can_name_a_file(self) -> None:
        self.add("music/song.mp3", "voice/one.wav", "voice/Żółty kot.OPUS", "clips/sea.mp4", "fonts/Main.ttf")
        found = self.files(
            "film.json",
            font="fonts/Main.ttf",
            audio={"file": "music/song.mp3", "volume": 1},
            voice=["voice/one.wav", {"file": "voice/Żółty kot.OPUS"}],
            scenes=[{"text": "Main", "clip": {"file": "clips/sea.mp4"}}, {"text": "song.", "font": "fonts/Main.ttf"}],
        )
        self.assertEqual(
            found, ["fonts/Main.ttf", "music/song.mp3", "voice/one.wav", "voice/Żółty kot.OPUS", "clips/sea.mp4"]
        )

    def test_every_file_of_a_text_film_is_found(self) -> None:
        names = ["fonts/a.ttf", "voice/one.wav", "music/song.mp3", "clips/sea.mp4", "fonts/b.otf", "fonts/c.ttf"]
        self.add(*names, "photos/wall.jpg", "data/texts.srt")
        found = self.files(
            "film.json",
            font=names[0],
            voice={"file": names[1]},
            music={"file": names[2], "ducking": True},
            scenes=[{"clip": {"file": names[3], "sound": True}, "texts": [{"text": "a", "font": names[4]}]}],
            captions={"file": "data/texts.srt", "font": names[5]},
        )
        self.assertEqual(found, names)
        behind = {"file": names[3], "fit": "contain", "fill": "image", "fill_image": "photos/wall.jpg"}
        self.assertEqual(self.files("film.json", scenes=[{"clip": behind}]), [names[3], "photos/wall.jpg"])

    def test_names_of_the_theme_in_a_text_film_stand_for_its_files(self) -> None:
        self.write(THEME.as_posix(), json.dumps(LOOK))
        self.add(*LOOK_FILES)
        found = self.files("film.json", font="brand.title", color="brand.title", scenes=[{"text": "brand.logo"}])
        self.assertEqual(found, ["fonts/Title.ttf"])
        self.assertEqual(self.files("film.json", logo="brand.logo"), ["brand/logo.svg"])
        with self.assertRaisesRegex(SpecError, r"has no font named brand\.titel"):
            self.find("film.json", font="brand.titel")

    def test_variables_of_the_theme_in_a_page_stand_for_its_files(self) -> None:
        self.write(THEME.as_posix(), json.dumps(LOOK))
        self.add(*LOOK_FILES)
        title, body, logo = LOOK_FILES
        for code, expected in (
            ("<style>h1 { font-family: var(--brand-font-title); color: var(--brand-title) }</style>", [title]),
            ("<style>p { font-family: var( --brand-font-body-text, serif ) }</style>", [body]),
            ("<script>style.getPropertyValue('--brand-logo')</script>", [logo]),
            ("<script>style.getPropertyValue(`--brand-font-${name}`)</script>", [title, body]),
            ("<script>fetch('/work/assets/brand/theme.json')</script>", [title, body, logo]),
            ("<style> /* var(--brand-logo) */ h1 { color: var(--brand-title) }</style><p>brand.logo</p>", []),
        ):
            with self.subTest(code):
                self.assertEqual(self.page_files(code), expected)

    def test_a_missing_file_of_the_theme_is_listed(self) -> None:
        self.write(THEME.as_posix(), json.dumps(LOOK))
        self.write(PAGE, "<style>h1 { background: var(--brand-logo) }</style>")
        self.assertEqual(self.find("motion.json", page=PAGE).unresolved, [(Path(PAGE), "/brand/logo.svg")])

    def test_a_drawing_leads_to_the_files_inside(self) -> None:
        self.add("reel/film/photo one.png", "reel/film/hand.woff2", "reel/film/export.png")
        self.write(
            "reel/film/card.svg",
            """<svg inkscape:export-filename="export.png"><style>@font-face { src: url('hand.woff2') }</style>
            <image xlink:href="photo%20one.png"/><use href="#a"/><use href = 'card.svg#b'/></svg>""",
        )
        found = self.page_files('<img src="card.svg">')
        self.assertEqual(sorted(found), ["reel/film/card.svg", "reel/film/hand.woff2", "reel/film/photo one.png"])

    def test_folders_code_and_text_files_are_not_assets(self) -> None:
        self.add("notes.txt", "texts.srt", "folder.mp3/a.txt")
        found = self.find("film.json", captions="texts.srt", note="notes.txt", folder="folder.mp3")
        self.assertEqual((found.files, [name for _, name in found.unresolved]), ([], ["folder.mp3"]))

    def test_a_page_leads_to_the_files_of_its_styles_and_scripts(self) -> None:
        self.add(*(f"reel/film/{name}.png" for name in ("tag", "bare", "poster", "script", "template", "one", "two")))
        self.add("reel/assets/my photo.jpg", "shared/fonts/Main.woff2", "reel/film/shape.svg")
        found = self.page_files(
            """<link href="style.css"><script type="module" src='film.js'></script><p>don't</p>
            <img src="tag.png"><p>it's</p><img src=bare.png><video poster='poster.png'></video>
            <img srcset="one.png 1x, two.png 2x">""",
            style_css="""@font-face { src: url(/shared/fonts/Main.woff2) }
            body { background: url("../assets/my%20photo.jpg?v=2"), url( shape.svg#icon ) }""",
            film_js="const a = 'script.png'; const b = `template.png`;",
        )
        pictures = ["tag", "poster", "bare", "one", "two"]
        expected = [f"reel/film/{name}.png" for name in pictures] + ["reel/assets/my photo.jpg"]
        expected += ["shared/fonts/Main.woff2", "reel/film/shape.svg"]
        expected += ["reel/film/script.png", "reel/film/template.png"]
        self.assertEqual(sorted(found), sorted(expected))

    def test_a_script_loads_data_relative_to_the_page_or_from_the_root(self) -> None:
        self.add("reel/film/a.png", "work/b.png", "reel/film/lib/c.png")
        self.write("reel/film/lib/start.js", 'fetch("data.json"); clip("work/b.png"); import("./part.mjs")')
        self.write("reel/film/lib/part.mjs", 'import "./start.js"; load("c.png")')
        found = self.page_files('<script src="lib/start.js"></script>', data_json='[{"image": "a.png"}]')
        self.assertEqual(sorted(found), ["reel/film/a.png", "reel/film/lib/c.png", "work/b.png"])

    def test_comments_do_not_count(self) -> None:
        self.add("reel/film/old.png", "reel/film/new.png")
        found = self.page_files(
            '<!-- <img src="old.png"> --><link href="style.css"><script src="film.js"></script>',
            style_css='/* a { background: url("old.png") } */ b { color: red; } /* url(old.png) */',
            film_js="""  // load('old.png')
            // if (a < b) don't load('old.png')
            const type = 'image/*'; load('new.png'); /* load('old.png') */ const link = 'https://example.com';""",
        )
        self.assertEqual(found, ["reel/film/new.png"])

    def test_a_comment_after_code_does_not_count(self) -> None:
        self.add("reel/film/old.png", "reel/film/new.png")
        for code in (
            "load('new.png');",
            'a["new.png"] = {}',
            "const b = `new.png`,",
            "const c = \"it's\", d = 'new.png';",
        ):
            with self.subTest(code):
                found = self.page_files("<script src='film.js'></script>", film_js=f"{code} // before: 'old.png'")
                self.assertEqual(found, ["reel/film/new.png"])

    def test_two_slashes_in_a_text_are_not_a_comment(self) -> None:
        self.add("reel/film/new.png")
        for code in (
            "const text = 'Kino // Lato', photo = 'new.png';",
            """s.split(/"/); const text = "Kino // Lato", photo = 'new.png';""",
            """const page = `\n<p>Kino // Lato</p><img src="new.png">`;""",
            "const link = 'https://example.org/', photo = 'new.png';",
        ):
            with self.subTest(code):
                found = self.page_files("<script src='film.js'></script>", film_js=code)
                self.assertEqual(found, ["reel/film/new.png"])
        for html in ('<p>Kino // Lato</p><img src="new.png">', '<p>\n// Lato <img src="new.png">\n</p>'):
            with self.subTest(html):
                self.assertEqual(self.page_files(html), ["reel/film/new.png"])

    def test_an_odd_quote_hides_no_file(self) -> None:
        self.add("reel/film/my photo.png")
        for code in (
            """const a = { text: 'Ekran 27"', photo: "my photo.png" };""",
            """const a = { text: "Rock 'til dawn", photo: 'my photo.png' };""",
            """s.split(/"/); load("my photo.png?v=2");""",
            """s.split(/`/);\nload(`my photo.png`);""",
            r"""body.innerHTML = "<img src=\"my photo.png\">";""",
        ):
            with self.subTest(code):
                found = self.page_files('<p>27" 4K</p><script src="film.js"></script>', film_js=code)
                self.assertEqual(found, ["reel/film/my photo.png"])
        for html in (
            '<p>Ekran 27" 4K</p><img src="my photo.png">',
            """<p>27"</p><p>it's</p><img src='my photo.png'>""",
            """<div data-photos="[&quot;my photo.png&quot;]"></div>""",
        ):
            with self.subTest(html):
                self.assertEqual(self.page_files(html), ["reel/film/my photo.png"])

    def test_a_name_that_an_odd_quote_cuts_is_listed(self) -> None:
        self.add("reel/film/it's.png")
        self.write(PAGE, """<p>Ekran 27" 4K</p><img src="it's.png"><img src="gone.png">""")
        found = self.find("motion.json", page=PAGE)
        self.assertEqual(found.files, [])
        self.assertEqual(found.unresolved, [(Path(PAGE), "s.png"), (Path(PAGE), "gone.png")])

    def test_a_picture_without_a_size_in_a_list_of_sizes_is_found(self) -> None:
        self.add("reel/film/one.png", "reel/film/two.png")
        found = self.page_files('<img srcset="one.png, two.png 2x">')
        self.assertEqual(found, ["reel/film/one.png", "reel/film/two.png"])

    def test_a_data_file_names_files_like_the_page_does(self) -> None:
        self.add("reel/film/img/near page.png", "reel/film/data/near data.png")
        self.write("reel/film/data/pictures.json", '["img/near page.png", "near data.png"]')
        found = self.page_files("<script>fetch('data/pictures.json')</script>")
        self.assertEqual(found, ["reel/film/img/near page.png", "reel/film/data/near data.png"])

    def test_an_animation_is_an_asset_and_its_names_are_not_followed(self) -> None:
        self.add("reel/film/icon.lottie", "reel/film/img/layer.png")
        texts = {"fr": 30, "ip": 0, "op": 60, "layers": [{"nm": "logo.ai"}, {"nm": "img/layer.png"}, {"nm": "old.png"}]}
        found = self.page_files(
            '<script src="film.js"></script>',
            film_js="lottie(a, 'icon.lottie'); lottie(b, 'star.json'); fetch('data.json')",
            star_json=json.dumps(texts),
            data_json='["img/layer.png"]',
        )
        self.assertEqual(sorted(found), ["reel/film/icon.lottie", "reel/film/img/layer.png", "reel/film/star.json"])

    def test_the_score_names_files_from_the_root_or_next_to_itself(self) -> None:
        self.add("music/beat.wav", "reel/film/hit.wav", "old.wav")
        self.write(PAGE, "<p>film</p>")
        self.write("reel/film/score.py", 'A = "music/beat.wav"\nB = f"{1}" + "hit.wav"  # "old.wav"\n')
        found = self.files("motion.json", page=PAGE, score="reel/film/score.py")
        self.assertEqual(found, ["music/beat.wav", "reel/film/hit.wav"])

    def test_the_page_of_a_composition_is_read_too(self) -> None:
        self.add("reel/film/logo.png")
        self.write(PAGE, '<img src="logo.png">')
        self.assertEqual(self.files("film.json", composition=PAGE), ["reel/film/logo.png"])

    def test_a_manifest_in_a_script_does_not_count_as_the_use_of_all_assets(self) -> None:
        self.add("work/assets/music/song.mp3")
        self.write("work/assets/manifest.json", '{"assets": [{"path": "music/song.mp3"}]}')
        self.assertEqual(self.page_files("<script>fetch('/work/assets/manifest.json')</script>"), [])

    def test_names_without_a_file_are_listed_with_their_source(self) -> None:
        self.write(PAGE, "<script>load('https://example.com/a.webp'); load('photos/' + n + '.jpg'); el.svg()</script>")
        found = self.find("motion.json", page=PAGE, audio="gone.mp3")
        self.assertEqual(found.files, [])
        page = [(Path(PAGE), "https://example.com/a.webp"), (Path(PAGE), ".jpg")]
        self.assertEqual(found.unresolved, [(Path("reel/data/motion.json"), "gone.mp3"), *page])

    def test_a_film_without_its_page_or_score_is_refused(self) -> None:
        self.write(PAGE, "<p>film</p>")
        for field in ("page", "score", "composition"):
            with (
                self.subTest(field),
                self.assertRaisesRegex(FileNotFoundError, r"^motion\.json: missing file gone\. Run"),
            ):
                self.find("motion.json", **{"page": PAGE, field: "gone"})

    def test_an_address_in_the_network_is_never_opened(self) -> None:
        with mock.patch.object(Path, "is_file", autospec=True, side_effect=Path.is_file) as is_file:
            found = self.find("film.json", audio="//server/a.mp3", logo="\\\\server\\a.png", font="near.ttf")
        self.assertEqual(len(found.unresolved), 3)
        self.assertEqual({call.args[0].name for call in is_file.call_args_list}, {"near.ttf", THEME.name})

    def test_a_file_outside_of_the_root_keeps_its_full_path(self) -> None:
        song = touch(self.root / "outside" / "song.mp3")
        film = touch(self.root / "inside" / "data" / "film.json", json.dumps({"audio": str(song)}).encode())
        self.assertEqual(used_assets(film, self.root / "inside").files, [song])

    def test_a_damaged_file_is_named(self) -> None:
        self.write(PAGE, "<script>fetch('data.json')</script>")
        self.write("reel/film/data.json", "{")
        with self.assertRaisesRegex(ValueError, r"^cannot read data\.json: "):
            self.find("motion.json", page=PAGE)
        self.write("reel/film/score.py", "def compose(:")
        with self.assertRaisesRegex(ValueError, r"^cannot read score\.py: "):
            self.find("motion.json", score="reel/film/score.py")
        with self.assertRaisesRegex(SpecError, r"^film\.json: must hold a JSON object"):
            used_assets(self.write("reel/data/film.json", "[]"), self.root)


class NamedFilesTests(unittest.TestCase):
    def test_files_are_found_from_the_run_folder_and_from_the_page(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        film, page = root / "reel/data/motion.json", root / "reel/film/index.html"
        files = {touch(root / name) for name in ("work/hat.png", "reel/film/coat.png")}
        texts = ("work/hat.png", "coat.png", "gone.png", "Winter hat", "", "49.90")
        self.assertEqual(
            {file.resolve() for file in named_files(texts, film, page, root)}, {file.resolve() for file in files}
        )


class LinkedFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write(self, path: str, text: str = "") -> Path:
        return touch(self.root / path, text.encode())

    def linked(self, *files: Path) -> list[str]:
        return sorted(file.relative_to(self.root).as_posix() for file in linked_files(files, self.root))

    def test_files_of_every_type_are_followed_until_the_last_one(self) -> None:
        film = self.write("reel/film.json", '{"captions": {"file": "texts.srt"}, "data": "data/a.json", "text": "1.5"}')
        self.write("texts.srt", "photo.png")
        self.write("data/a.json", '["b.py", "reel/film.json", "photo", "gone.png"]')
        self.write("data/b.py", 'NAME = "photo.png"')
        self.write("photo.png")
        self.write("photo")
        self.assertEqual(self.linked(film), ["data/a.json", "data/b.py", "photo.png", "reel/film.json", "texts.srt"])

    def test_a_script_names_files_like_its_page_does(self) -> None:
        page = self.write("reel/film/index.html", '<script src="lib/start.js"></script>')
        script = self.write("reel/film/lib/start.js", "load('../../photo.png')")
        self.write("photo.png")
        self.assertEqual(self.linked(script), [])
        for files in ((page, script), (script, page)):
            self.assertEqual(self.linked(*files), ["photo.png", "reel/film/lib/start.js"])

    def test_the_theme_counts_only_when_a_film_uses_it(self) -> None:
        self.write(THEME.as_posix(), json.dumps(LOOK))
        for name in LOOK_FILES:
            self.write(name)
        for name, text, expected in (
            ("film.json", {"color": "brand.title"}, []),
            ("film.json", {"scenes": [{"font": "brand.title"}]}, ["fonts/Title.ttf"]),
            ("film.json", {"font": "brand.gone", "scenes": [{"text": "brand.title"}]}, []),
            ("index.html", "var(--brand-title)", []),
            ("index.html", "var(--brand-logo)", ["brand/logo.svg"]),
        ):
            with self.subTest(text):
                file = self.write(name, text if isinstance(text, str) else json.dumps(text))
                self.assertEqual(self.linked(file), sorted([*expected, THEME.as_posix()]))
        for name, text in (("film.json", '{"font": "a.ttf", "text": "brand.title"}'), ("index.html", "brand")):
            with self.subTest(text):
                self.assertEqual(self.linked(self.write(name, text)), [])

    def test_a_damaged_file_names_nothing_and_stops_nothing(self) -> None:
        self.write("photo.png")
        page = self.write("index.html", "var(--brand-logo) <img src='photo.png'><script src='film.js'></script>")
        self.write(THEME.as_posix(), "{")
        self.write("film.js", "fetch('data.json'); fetch('score.py')")
        self.write("data.json", "{")
        self.write("score.py", "def compose(:")
        found = self.linked(page, self.root / "gone.html")
        self.assertEqual(found, ["data.json", "film.js", "photo.png", "score.py", THEME.as_posix()])
