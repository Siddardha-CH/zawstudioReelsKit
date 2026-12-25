import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.project.used_assets import UsedAssets, used_assets
from reelskit.schema import SpecError
from support import touch

PAGE = "reel/film/index.html"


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
        self.assertEqual({call.args[0].name for call in is_file.call_args_list}, {"near.ttf"})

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
