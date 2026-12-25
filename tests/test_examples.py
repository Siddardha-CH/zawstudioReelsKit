import contextlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from reelskit import ci
from reelskit.film.spec import load_spec
from reelskit.motion.timeline import load_sequence
from reelskit.project import assets, captions, config
from support import ROOT, touch

EXAMPLES = ROOT / ci.EXAMPLES
TEXT_FILES = frozenset({".css", ".html", ".js", ".json", ".md", ".py", ".srt"})
GENERATED = frozenset({"out", "__pycache__"})


class ExampleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(ROOT))

    def test_both_engines_have_an_example(self) -> None:
        engines = {path.name for path in EXAMPLES.glob("*/data/*.json")}
        self.assertLessEqual({"film.json", "motion.json"}, engines)

    def test_examples_follow_the_rules_without_warnings(self) -> None:
        for path in EXAMPLES.glob("*/data/reel.json"):
            project = path.parents[1]
            with self.subTest(project.name):
                self.assertEqual(config.check_project(project), [])
                self.assertEqual(config.warnings(project), [])
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["slug"], project.name)
                self.assertEqual(
                    config.film_length(project), json.loads(path.read_text(encoding="utf-8"))["duration_s"]
                )

    def test_captions_match_their_srt_file(self) -> None:
        project = EXAMPLES / "animated-film"
        texts, problems = captions.parse_srt((project / "captions.srt").read_text(encoding="utf-8"))
        self.assertEqual((problems, texts), ([], captions.load(project / "data" / captions.FILE_NAME)))

    def test_text_film_shows_its_captions(self) -> None:
        project = EXAMPLES / "text-film"
        style = load_spec(project / "data/film.json").captions
        assert style is not None
        self.assertEqual(ROOT / style.file, project / "data" / captions.FILE_NAME)
        self.assertGreater(len(captions.load(ROOT / style.file)), 1)

    def test_scenes_fill_the_animated_film(self) -> None:
        project = EXAMPLES / "animated-film"
        self.assertEqual(load_sequence(project / "data/timeline.json").end, config.film_length(project))

    def test_every_file_that_is_not_text_has_a_license(self) -> None:
        store = EXAMPLES / "assets"
        licensed = {store / record.path for record in assets.load_manifest(store) if record.license}
        files = {
            path
            for path in EXAMPLES.rglob("*")
            if path.is_file() and path.suffix not in TEXT_FILES and not GENERATED & set(path.parts)
        }
        self.assertTrue(files)
        self.assertEqual(files - licensed, set())

    def test_readme_names_every_example(self) -> None:
        self.assertIn("(examples/README.md)", (ROOT / "README.md").read_text(encoding="utf-8"))
        named = set(re.findall(r"^\| \[([\w-]+)\]", (EXAMPLES / "README.md").read_text(encoding="utf-8"), re.MULTILINE))
        self.assertEqual(named, {path.parents[1].name for path in EXAMPLES.glob("*/data/reel.json")})


class ExampleCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_broken_example_fails_the_check(self) -> None:
        touch(self.root / "examples/broken/data/reel.json", b"{}")
        result = ci.check_projects(self.root)
        self.assertFalse(result.ok)
        self.assertIn("broken: reel.json: missing fields: duration_s, elements, format", result.message)

    def test_missing_file_fails_only_in_the_examples(self) -> None:
        record = assets.AssetRecord("font-main", "font", "fonts/main.ttf", "0" * 64, "OFL")
        for home, ok in (("work/assets", True), ("examples/assets", False)):
            (self.root / home).mkdir(parents=True)
            assets.save_manifest(self.root / home, [record])
            with self.subTest(home):
                self.assertEqual(ci.check_assets(self.root).ok, ok)


if __name__ == "__main__":
    unittest.main()
