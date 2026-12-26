import json
import tempfile
import unittest
from pathlib import Path

from reelskit.project.asset_usage import Source, Usage, find_usage, is_searched
from support import touch

ASSETS = "work/assets"
FILM = "work/projects/spring/film"
UNUSED = Usage(set(), set())
CERTAIN = Usage({"spring"}, set())
MAYBE = Usage(set(), {"spring"})


class UsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.problems: list[str] = []

    def usage(self, sources: dict[str, str], *assets: str, encoding: str = "utf-8") -> dict[str, Usage]:
        """Write the files of the project spring and the assets, and return the usage of each asset."""
        for name, content in sources.items():
            touch(self.root / name, content.encode(encoding))
        for name in assets:
            touch(self.root / name)
        return find_usage(self.root, [Source(name, "spring") for name in sources], assets, self.problems)

    def assert_usage(self, expected: Usage, text: str, source: str, asset: str = f"{ASSETS}/brand/logo.png") -> None:
        with self.subTest(text=text, source=source):
            self.assertEqual(self.usage({source: text}, asset), {asset: expected})
            (self.root / source).unlink()

    def test_every_way_to_write_a_path_is_found(self) -> None:
        for source, text in (
            ("index.html", '<img src="../../../assets/brand/logo.png">'),
            ("index.html", "<img src=/work/assets/brand/logo.png>"),
            ("index.html", '<img srcset="./../../../assets/brand/logo.png?v=1 1x, other.png 2x">'),
            ("index.html", "<div style=\"background: url('../../../assets/brand/logo.png')\"></div>"),
            ("style.css", ".logo { background: url( ../../../assets/brand/logo.png#top ) }"),
            ("style.css", '@import "x.css"; .logo { background: url("../../../assets//brand/LOGO.PNG") }'),
            ("film.js", "const logo = `../../../assets/brand/logo.png`;"),
            ("film.js", "load('work/assets/brand/logo.png')"),
            ("data.json", json.dumps({"logo": "work/assets/brand/logo.png"})),
            ("data.json", json.dumps({"logo": "work\\assets\\brand\\logo.png"})),
            ("data.json", '{"broken": "work/assets/brand/logo.png",'),
            ("score.py", 'LOGO = Path(r"work\\assets\\brand\\logo.png")'),
            ("mark.svg", '<image href="../../../assets/brand/logo.png"/>'),
        ):
            self.assert_usage(CERTAIN, text, f"{FILM}/{source}")

    def test_special_characters_in_a_name(self) -> None:
        asset = f"{ASSETS}/photos/Łódź & Tom's day (1).jpg"
        for source, text in (
            ("index.html", '<img src="/work/assets/photos/Łódź &amp; Tom&#39;s day (1).jpg">'),
            ("index.html", "<img src=/work/assets/photos/%C5%81%C3%B3d%C5%BA%20%26%20Tom%27s%20day%20%281%29.jpg?v=2>"),
            ("data.json", json.dumps({"photo": asset})),
            ("film.js", f'const photo = "{asset}"'),
        ):
            self.assert_usage(CERTAIN, text, f"{FILM}/{source}", asset)

    def test_escaped_characters_in_a_name(self) -> None:
        asset = f"{ASSETS}/photos/Łódź & Tom's \U0001f389 (1).jpg"
        for source, text, expected in (
            ("film.js", f"add({json.dumps(asset)})", CERTAIN),
            ("film.js", r"add('/work/assets/photos/\u0141ódź & Tom\'s 🎉 (1).jpg')", MAYBE),
            ("style.css", r"i { background: url(/work/assets/photos/Łódź\ \&\ Tom\'s\ 🎉\ \(1\).jpg) }", MAYBE),
        ):
            self.assert_usage(expected, text, f"{FILM}/{source}", asset)

    def test_name_with_decomposed_letters_is_the_same_name(self) -> None:
        asset = f"{ASSETS}/photos/Zo\u0308e.jpg"
        self.assert_usage(CERTAIN, '<img src="/work/assets/photos/Z\u00f6e.jpg">', f"{FILM}/index.html", asset)

    def test_path_in_a_script_counts_from_the_folder_of_the_page(self) -> None:
        asset = "work/projects/spring/assets/logo.png"
        script = f"{FILM}/scripts/deep/film.js"
        text = 'draw("../assets/logo.png")'
        self.assertEqual(self.usage({script: text, f"{FILM}/index.html": ""}, asset), {asset: CERTAIN})

    def test_name_that_code_completes_is_maybe_used(self) -> None:
        names = [f"{ASSETS}/photos/{name}" for name in ("day-1.jpg", "day-2.jpg", "night.jpg", "day-1.png")]
        for source, text, expected in (
            ("film.js", "add(`../../../assets/photos/day-${number}.jpg`)", (MAYBE, MAYBE, UNUSED, MAYBE)),
            ("film.js", 'add("../../../assets/photos/day-" + number + ".jpg")', (MAYBE, MAYBE, UNUSED, MAYBE)),
            ("film.js", "const folder = '/work/assets/photos/'", (MAYBE, MAYBE, MAYBE, MAYBE)),
            ("score.py", 'open(PHOTOS / f"day-{number:02d}.jpg")', (MAYBE, MAYBE, UNUSED, UNUSED)),
            ("score.py", 'open(PHOTOS / "night.jpg")', (UNUSED, UNUSED, MAYBE, UNUSED)),
            (
                "film.js",
                'add(folder + "day-" + String(number).padStart(2, "0") + ".jpg")',
                (MAYBE, MAYBE, UNUSED, UNUSED),
            ),
            ("film.js", "add(`url(${folder}/day-${number + 1}.jpg)`)", (MAYBE, MAYBE, UNUSED, UNUSED)),
            ("score.py", 'open(PHOTOS / f"day-{number}.{ending}")', (MAYBE, MAYBE, UNUSED, MAYBE)),
            ("score.py", 'open(PHOTOS / ("day-%03d.jpg" % number))', (MAYBE, MAYBE, UNUSED, UNUSED)),
            ("score.py", 'PHOTOS.glob("*.png")', (UNUSED, UNUSED, UNUSED, MAYBE)),
            ("film.js", "add(`/work/assets/${kind}/${name}.png`)", (UNUSED, UNUSED, UNUSED, MAYBE)),
            ("film.js", "add(`${name}.jpg`)", (UNUSED, UNUSED, UNUSED, UNUSED)),
        ):
            with self.subTest(text=text):
                found = self.usage({f"{FILM}/{source}": text}, *names)
                self.assertEqual(tuple(found[name] for name in names), expected)

    def test_folder_that_is_written_makes_the_files_below_maybe_used(self) -> None:
        for source, text, expected in (
            ("film.js", "add(`${assets}/photos/${number}.jpg`)", MAYBE),
            ("film.js", "add(`/work/assets/photos/tr${number}/1.jpg`)", MAYBE),
            ("film.js", 'path.join(root, "photos", name)', MAYBE),
            ("data.json", '{"folder": "work/assets/photos"}', MAYBE),
            ("score.py", 'PHOTOS = ROOT / "work" / "assets" / "photos"', MAYBE),
            ("score.py", 'PHOTOS = ASSETS / "photos"', MAYBE),
            ("score.py", 'PHOTOS = Path("work", "assets", "photos")', MAYBE),
            ("score.py", 'glob("work/assets/photos/**/*.jpg")', MAYBE),
            ("film.js", "const assets = '/work/assets/'", UNUSED),
            ("film.js", "add(`/work/assets/photos/night/${number}.jpg`)", UNUSED),
            ("data.json", '{"photos": 3}', UNUSED),
            ("index.html", "<photos></photos><a href=https://example.com/photos/>", UNUSED),
        ):
            self.assert_usage(expected, text, f"{FILM}/{source}", f"{ASSETS}/photos/trip/1.jpg")

    def test_folder_that_a_call_joins_makes_the_files_below_maybe_used(self) -> None:
        here = "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        module = "dirname(fileURLToPath(import.meta.url))"
        for source, text in (
            ("score.py", here + 'os.path.join(HERE, "..", "..", "assets", "music", f"{n}.wav")'),
            ("score.py", 'os.path.join(os.path.dirname(__file__), "..", "..", "assets", "music", f"{n}.wav")'),
            ("score.py", 'MUSIC = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "music")'),
            ("score.py", 'os.path.join(os.getcwd(), "work", "assets", "music", n + ".wav")'),
            ("score.py", 'os.path.join(BASE, "assets", "music", f"{str(i).zfill(2)}.wav")'),
            ("score.py", 'os.path.join(BASE, "assets", "music", str(i).zfill(2) + ".wav")'),
            ("score.py", 'os.path.join(\n    folder(),\n    "assets",\n    "music",\n    f"{n}.wav",\n)'),
            ("score.py", 'os.path.join(ASSETS, "music", f"{n}.wav")'),
            ("score.py", 'os.path.join(os.environ["ASSETS"], "music", n + ".wav")'),
            ("score.py", 'Path(__file__).parent.joinpath("..", "..", "assets", "music", f"{n}.wav")'),
            ("score.py", 'Path(os.getcwd(), "work", "assets", "music", n + ".wav")'),
            ("film.js", f"path.join({module}, '../../../assets', 'music', `${{n}}.wav`)"),
            ("film.js", f"path.resolve({module}, 'music', n + '.wav')"),
        ):
            self.assert_usage(MAYBE, text, f"{FILM}/{source}", f"{ASSETS}/music/kick.wav")
            self.assert_usage(UNUSED, text, f"{FILM}/{source}", f"{ASSETS}/photos/a.jpg")

    def test_folders_side_by_side_make_the_files_below_maybe_used(self) -> None:
        for source, text, expected in (
            ("score.py", 'FOLDER = ("work", "assets", "music")', MAYBE),
            ("score.py", 'read("assets",  # shared\n     "music", name)', MAYBE),
            ("score.py", 'root() + os.sep + "assets" + os.sep + "music" + os.sep + name', MAYBE),
            ("film.js", "[root, 'assets', 'music', `${n}.wav`].join('/')", MAYBE),
            ("score.py", 'os.path.join(root(), "work", "assets")', UNUSED),
            ("score.py", 'os.path.join(root(), "assets", "photos", f"{n}.wav")', UNUSED),
            ("score.py", 'os.path.join(root(), "assets", "music", "song.wav")', UNUSED),
            ("score.py", 'SONG = ROOT / "work" / "assets" / "music" / "song.wav"', UNUSED),
            ("score.py", 'SONG = Path(__file__).parents[3] / "assets" / "music" / "song.wav"', UNUSED),
            ("score.py", 'FIRST = "assets"\nSECOND = "music"', UNUSED),
            ("film.js", "list.join(' ')\nadd('music')", UNUSED),
            ("data.json", '{"assets": 1, "music": 2}', UNUSED),
            ("data.json", '{"tags": ["photos", "music"]}', UNUSED),
        ):
            self.assert_usage(expected, text, f"{FILM}/{source}", f"{ASSETS}/music/kick.wav")

    def test_folder_next_to_the_film_that_a_script_joins(self) -> None:
        own, other = (f"work/projects/{project}/assets/1.png" for project in ("spring", "autumn"))
        for text in (
            'os.path.join(os.path.dirname(__file__), "..", "assets", f"{n}.png")',
            'PICTURES = Path(__file__).parents[1] / "assets"',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.usage({f"{FILM}/score.py": text}, own, other), {own: MAYBE, other: UNUSED})

    def test_name_inside_a_longer_text_is_maybe_used(self) -> None:
        for source, text, expected in (
            ("film.js", 'const files = "logo.png|other.png".split("|")', MAYBE),
            ("film.js", 'load("/resize?file=logo.png&width=200")', MAYBE),
            ("index.html", "<img src=http://localhost:8000/work/assets/brand/logo.png>", MAYBE),
            ("list.csv", "1;brand;logo.png", MAYBE),
            ("film.js", 'load("https://example.com/resize?file=logo.png")', UNUSED),
            ("film.js", 'load("biglogo.png|big-logo.png|logo.png2")', UNUSED),
        ):
            self.assert_usage(expected, text, f"{FILM}/{source}")
        self.assert_usage(MAYBE, "1;my day.jpg;2", f"{FILM}/list.csv", f"{ASSETS}/photos/my day.jpg")

    def test_text_in_another_encoding(self) -> None:
        asset = f"{ASSETS}/photos/Łódź.jpg"
        source = f"{FILM}/index.html"
        text = f'<img src="/{asset}">'
        self.assertEqual(self.usage({source: text}, asset, encoding="utf-16"), {asset: CERTAIN})
        self.assertEqual(self.problems, [])
        self.assertEqual(self.usage({source: text}, asset, encoding="cp1250"), {asset: MAYBE})
        self.assertEqual(
            self.problems,
            [f"{source} is not saved as UTF-8, so assets with special letters in their names can look unused"],
        )

    def test_file_with_the_same_name_in_another_place_is_not_the_asset(self) -> None:
        touch(self.root / FILM / "logo.png")
        self.assert_usage(UNUSED, '<img src="logo.png">', f"{FILM}/index.html")
        self.assert_usage(UNUSED, '<img src="https://example.com/logo.png">', f"{FILM}/index.html")
        for text in ('open(BRAND / "logo.png")', 'open(os.path.join(brand(), "logo.png"))'):
            self.assert_usage(MAYBE, text, f"{FILM}/score.py")

    def test_file_that_names_itself_is_not_used(self) -> None:
        asset = f"{ASSETS}/brand/logo.svg"
        self.assert_usage(UNUSED, '<svg docname="logo.svg"/>', asset, asset)

    def test_unreadable_file_is_named_and_the_others_are_searched(self) -> None:
        asset = f"{ASSETS}/brand/logo.png"
        source = f"{FILM}/index.html"
        touch(self.root / source, f'<img src="/{asset}">'.encode())
        missing = Source(f"{FILM}/gone.js", "spring")
        usage = find_usage(self.root, [missing, Source(source, "spring")], [asset], self.problems)
        self.assertEqual(usage, {asset: CERTAIN})
        self.assertEqual(len(self.problems), 1)
        self.assertRegex(self.problems[0], rf"^cannot read {FILM}/gone\.js \(.+\), so the assets that it uses can look")

    def test_manifests_and_briefs_prove_no_use(self) -> None:
        for name, expected in (
            ("projects/spring/data/film.json", True),
            ("projects/spring/film/Page.HTML", True),
            ("projects/spring/data/manifest.json", True),
            ("projects/spring/video/list.txt", True),
            ("projects/spring/brief.md", False),
            ("assets/manifest.json", False),
            ("assets/fonts/OFL.txt", False),
        ):
            with self.subTest(name=name):
                self.assertEqual(is_searched(Path("work") / name), expected)


if __name__ == "__main__":
    unittest.main()
