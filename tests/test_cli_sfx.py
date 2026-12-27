import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.project import sfx
from reelskit.project.assets import sha256_file
from reelskit.project.licenses import KIT_LICENSE
from reelskit.sound.library import EFFECTS
from support import FONT, scene, touch

HAS_PACKAGES = all(importlib.util.find_spec(name) is not None for name in sfx.PACKAGES)
FILM: dict[str, Any] = {
    "duration_s": 4,
    "size": [1080, 1920],
    "background": "#0B0B0F",
    "font": FONT,
    "scenes": [scene(), scene(start=2, end=4, name="menu")],
}


class SfxCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def run_command(self, *words: str) -> tuple[int, list[str], str]:
        """Return the exit code, the printed lines and the errors."""
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = main(list(words))
        return code, output.getvalue().splitlines(), errors.getvalue()


class ListTests(SfxCase):
    def test_every_effect_is_listed_with_its_moment(self) -> None:
        code, lines, errors = self.run_command("sfx", "list")
        self.assertEqual((code, errors), (0, ""))
        for name, moment in EFFECTS.items():
            self.assertTrue(any(line.startswith(name) and line.endswith(moment) for line in lines), name)

    def test_unknown_names_and_projects_are_explained(self) -> None:
        for words, message in (
            (("play", "woosh"), "unknown effect 'woosh'. Available: "),
            (("add", "woosh", "reel"), "unknown effect 'woosh'. Available: "),
            (("add", "whoosh", "reel"), "no such project: reel"),
            (("add", "whoosh", "work/projects"), f"no such project: {Path('work/projects')}"),
        ):
            with self.subTest(words):
                Path("work/projects/reel/data").mkdir(parents=True, exist_ok=True)
                code, _, errors = self.run_command("sfx", *words)
                self.assertEqual(code, 2)
                self.assertIn(message, errors)
        self.assertFalse(Path("reel").exists())
        self.assertEqual(list(Path("work/projects").iterdir()), [Path("work/projects/reel")])


class PlayTests(SfxCase):
    def play(self, *programs: str, code: int = 0) -> tuple[int, list[str], str, list[list[str]]]:
        """Play two variants on a computer that has only these programs, and return the calls of the player too."""
        result = subprocess.CompletedProcess([], code, b"", b"no sound card\n")
        saved = sfx.SavedEffect("click", 1, Path("click-1.wav"), 0.09, 0)
        with (
            mock.patch("shutil.which", side_effect=lambda name: name if name in programs else None),
            mock.patch("reelskit.project.sfx.write", return_value=saved),
            mock.patch("subprocess.run", return_value=result) as run,
        ):
            answer = self.run_command("sfx", "play", "click", "--seed", "1", "3")
        return *answer, [call.args[0] for call in run.call_args_list]

    def test_the_first_player_of_the_computer_is_used(self) -> None:
        for programs, start in ((("aplay", "ffplay"), "ffplay"), (("afplay",), "afplay"), (("aplay",), "aplay")):
            with self.subTest(programs):
                code, lines, _, calls = self.play(*programs)
                self.assertEqual((code, lines), (0, ["[OK] played click, seed 1", "[OK] played click, seed 3"]))
                self.assertEqual([(call[0], call[-1]) for call in calls], [(start, "click-1.wav")] * 2)

    def test_a_computer_without_a_player_gets_advice(self) -> None:
        code, _, errors, _ = self.play()
        self.assertEqual(code, 2)
        self.assertIn("no program that plays sound was found: install ffmpeg with ffplay", errors)

    def test_an_error_of_the_player_is_shown(self) -> None:
        code, lines, errors, calls = self.play("ffplay", code=1)
        self.assertEqual((code, lines, len(calls)), (2, [], 1))
        self.assertIn("ffplay failed: no sound card", errors)


@unittest.skipUnless(HAS_PACKAGES, "numpy and scipy are not installed")
class AddTests(SfxCase):
    def test_the_printed_line_works_in_film_json(self) -> None:
        touch(Path(FONT))
        film = touch(Path("reel/data/film.json"), json.dumps(FILM).encode())
        code, lines, errors = self.run_command("sfx", "add", "whoosh", "reel", "--seed", "1", "2")
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(sum("is loudest" in line for line in lines), 2)
        tracks = json.loads("{" + lines[-1].removeprefix("In film.json: ") + "}")
        track = tracks["tracks"][0]
        self.assertEqual(track["file"], "reel/assets/sfx/kit/whoosh-1.wav")
        self.assertLess(track["at"], -0.3)
        track["scene"] = "menu"
        film.write_text(json.dumps(FILM | tracks), encoding="utf-8")
        code, lines, errors = self.run_command("credits", "reel", "--own")
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(lines[1], "No file in this film needs a credit in the post.")
        self.assertTrue(any(KIT_LICENSE in line for line in lines))

    def test_the_credit_of_another_sound_stays(self) -> None:
        touch(Path(FONT))
        door, name = touch(Path("reel/assets/sfx/door.wav"), b"door"), "reel/assets/sfx/door.wav"
        manifest = Path("reel/assets/manifest.json")
        entry = {"id": "door", "kind": "music", "path": "sfx/door.wav", "sha256": sha256_file(door)}
        entry |= {"license": "CC BY 4.0", "title": "Door", "author": "Ada", "source": "https://example.com/door"}
        manifest.write_text(json.dumps({"version": 1, "assets": [entry]}), encoding="utf-8")
        film = FILM | {"tracks": [{"file": name, "role": "effect"}]}
        touch(Path("reel/data/film.json"), json.dumps(film).encode())
        before = self.run_command("credits", "reel", "--own")
        self.assertEqual(before[0], 0, before)
        self.assertTrue(any("Ada" in line for line in before[1]))
        self.assertEqual(self.run_command("sfx", "add", "click", "reel")[0], 0)
        self.assertEqual(self.run_command("credits", "reel", "--own"), before)
        kit = {"file": "reel/assets/sfx/kit/click-1.wav", "role": "effect"}
        touch(Path("reel/data/film.json"), json.dumps(film | {"tracks": [*film["tracks"], kit]}).encode())
        code, lines, errors = self.run_command("credits", "reel", "--own")
        self.assertEqual((code, errors), (0, ""))
        for text in ("Ada", KIT_LICENSE):
            self.assertTrue(any(text in line for line in lines), text)

    def test_an_animated_film_gets_the_line_for_its_score(self) -> None:
        touch(Path("reel/data/motion.json"), json.dumps({"page": "page.html", "duration": 4}).encode())
        _, lines, _ = self.run_command("sfx", "add", "click", "reel", "--seed", "3")
        self.assertIn('bus.add(effect("click", 3), at=1.5)', lines[-1])
        self.assertFalse(any("is loudest" in line for line in lines))

    def test_json_names_the_files_and_their_times(self) -> None:
        Path("reel/data").mkdir(parents=True)
        code, lines, _ = self.run_command("sfx", "add", "rise", "reel", "--json")
        answer = json.loads("\n".join(lines))
        self.assertEqual((code, answer["ok"]), (0, True))
        names = [Path(file).name for file in answer["files"]]
        self.assertEqual(names, ["rise-1.wav", "manifest.json"])
        effect = answer["data"]["effects"][0]
        self.assertEqual((effect["name"], effect["seed"]), ("rise", 1))
        self.assertLess(effect["loudest_s"], effect["length_s"])


if __name__ == "__main__":
    unittest.main()
