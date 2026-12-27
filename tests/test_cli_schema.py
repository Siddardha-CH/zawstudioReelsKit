import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.cli.app import main
from reelskit.project.json_schema import FILES, build_schema, schema_name
from support import ROOT, touch

PROJECT = Path("work", "projects", "my-film")


class SchemaCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_reels(self, *arguments: str) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(list(arguments)), 0, self.errors.getvalue())
        return output.getvalue()

    def values(self, *arguments: str) -> Any:
        return json.loads(self.run_reels(*arguments, "--json"))["data"]

    def test_without_a_file_every_schema_is_listed_with_the_command_that_saves_them(self) -> None:
        *_, command = lines = self.run_reels("schema").splitlines()
        self.assertEqual([line.split() for line in lines[2:-1]], [[file, schema_name(file)] for file in FILES])
        self.assertIn("`reels schema --out schemas`", command)
        listed = [{"file": file, "schema_file": schema_name(file)} for file in FILES]
        self.assertEqual(self.values("schema"), {"schemas": listed})

    def test_the_schema_of_a_file_is_printed_as_plain_json(self) -> None:
        self.assertEqual(json.loads(self.run_reels("schema", "film.json")), build_schema("film.json"))
        self.assertEqual(self.values("schema", "film.json"), {"schema": build_schema("film.json")})

    def test_an_unknown_file_names_the_known_ones(self) -> None:
        with self.assertRaises(SystemExit) as stop:
            main(["schema", "films.json"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("invalid choice: 'films.json'", self.errors.getvalue())
        self.assertIn("captions.json", self.errors.getvalue())

    def test_all_schemas_are_saved_and_never_replace_a_data_file(self) -> None:
        own = touch(PROJECT / "data" / "film.json", b"my own film")
        self.run_reels("schema", "--out", str(own.parent))
        self.assertEqual(own.read_bytes(), b"my own film")
        saved = {path.name for path in own.parent.glob("*.schema.json")}
        self.assertEqual(saved, {schema_name(file) for file in FILES})
        self.assertEqual(json.loads((own.parent / "film.schema.json").read_bytes()), build_schema("film.json"))

    def test_one_schema_is_saved_in_a_new_folder(self) -> None:
        text = self.run_reels("schema", "captions.json", "--out", "new/schemas")
        self.assertIn(f"saved the schema of captions.json: {Path('new', 'schemas', 'captions.schema.json')}", text)
        self.assertEqual([path.name for path in Path("new", "schemas").iterdir()], ["captions.schema.json"])

    def test_a_new_project_names_no_schema_but_can_name_one(self) -> None:
        self.run_reels("init", "my-film")
        self.run_reels("check", str(PROJECT))
        for file in ("reel.json", "motion.json"):
            path = PROJECT / "data" / file
            document = json.loads(path.read_bytes())
            self.assertNotIn("$schema", document)
            named = {"$schema": f"../../../../schemas/{schema_name(file)}"} | document
            path.write_text(json.dumps(named), encoding="utf-8")
        self.run_reels("check", str(PROJECT))

    def test_the_documentation_connects_every_schema_that_its_command_saves(self) -> None:
        guide = (ROOT / "docs" / "architecture" / "02-pipeline.md").read_text(encoding="utf-8")
        section = guide.partition("\n## Help in your editor\n")[2].partition("\n## ")[0]
        command, settings = (part.partition("\n```")[0] for part in re.split(r"```(?:bash|json)\n", section)[1:])
        self.run_reels(*command.split()[1:])
        connected = {rule["fileMatch"][0]: Path(rule["url"]) for rule in json.loads(settings)["json.schemas"]}
        self.assertEqual(list(connected), [f"data/{file}" for file in FILES])
        for file, saved in zip(FILES, connected.values(), strict=True):
            self.assertEqual(json.loads(saved.read_bytes()), build_schema(file))


if __name__ == "__main__":
    unittest.main()
