import contextlib
import io
import json
import shutil
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.film.providers import FfmpegProvider, HyperframesProvider
from reelskit.film.soundtrack import Track
from reelskit.project import workspace
from support import scene, touch

VOICE, *OTHERS = (Track(Path(f"{role}.wav"), "anull", role) for role in ("voice", "music", "effect", "clip"))
MIX = Track(Path("mix.wav"), "anull", sources=(VOICE, *OTHERS))


class StemOptionTests(unittest.TestCase):
    """Runs the real command. The engine saves a small file as the film and gives the sound of a test."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.object(shutil, "which", return_value=None))
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        self.engine = self.enterContext(mock.patch.object(FfmpegProvider, "render", side_effect=self.draw))
        self.enterContext(mock.patch("subprocess.run", side_effect=self.ffmpeg))
        self.sound: Track | None = MIX
        self.reels("init", "reel")
        self.project = workspace.PROJECTS / "reel"
        self.out = self.project / "out"
        (self.project / "data/motion.json").unlink()
        touch(Path("Main.ttf"))
        self.film({"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"})

    def film(self, content: dict[str, Any]) -> None:
        touch(self.project / "data/film.json", json.dumps(content | {"scenes": [scene()]}).encode())

    def draw(self, *arguments: Any) -> Path:
        report: Callable[[Track | None], None] | None = arguments[6]
        if report is not None:
            report(self.sound)
        return touch(arguments[2], b"film")

    @staticmethod
    def ffmpeg(command: list[str], **_: Any) -> CompletedProcess[str]:
        touch(Path(command[-1]), b"sound")
        return CompletedProcess(command, 0, "", "")

    def reels(self, *arguments: object, code: int = 0) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(main([*map(str, arguments)]), code, output.getvalue())
        return output.getvalue()

    def render(self, *options: object, code: int = 0) -> str:
        return self.reels("render", self.project, "--skip-loudness", *options, code=code)

    def names(self, folder: Path | None = None) -> set[str]:
        return {file.name for file in (folder or self.out).iterdir()}

    def test_every_saved_file_is_named(self) -> None:
        output = self.render("--stems")
        for content, name in (
            ("voice", "voice.wav"),
            ("music", "music.wav"),
            ("effects", "effect.wav"),
            ("sound of the clips", "clip.wav"),
            ("film without music", "no-music.mp4"),
        ):
            self.assertIn(f"[OK] saved the {content}: {self.out / 'reel'}.{name}\n", output)

    def test_render_without_the_option_saves_only_the_film(self) -> None:
        self.render()
        self.assertEqual(self.names(), {"reel.mp4"})

    def test_files_follow_the_name_of_the_film(self) -> None:
        self.sound = VOICE
        self.render("--stems", "--out", "client/final.mp4")
        self.assertEqual(self.names(Path("client")), {"final.mp4", "final.voice.wav"})
        details = json.loads(self.render("--stems", "--keep", "--json"))
        saved = [Path(file).name for file in details["files"]]
        self.assertIn("reel.voice.wav", saved)
        self.assertIn("reel.voice.wav", self.names())

    def test_file_of_an_earlier_render_is_named(self) -> None:
        self.render("--stems")
        self.sound = VOICE
        output = self.render("--stems")
        self.assertEqual(output.count("is from an earlier render, so it does not belong to the new film"), 4)
        self.assertIn(f"[WARN] {self.out / 'reel.music.wav'} is from an earlier render", output)

    def test_sound_of_the_film_is_not_replaced(self) -> None:
        own = touch(self.out / "reel.voice.wav", b"my recording")
        film = json.loads((self.project / "data/film.json").read_bytes())
        self.film(film | {"voice": {"file": own.as_posix()}})
        self.assertIn("the film uses", self.render("--stems", code=2))
        self.assertEqual(own.read_bytes(), b"my recording")
        self.assertEqual(self.names(), {"reel.voice.wav"})

    def test_film_without_separate_sounds_is_refused(self) -> None:
        self.sound = None
        self.assertIn("no sound of its own, so there are no stems to save. Render it", self.render("--stems", code=2))
        self.assertEqual(self.names(), set())

    def test_preview_has_no_stems(self) -> None:
        message = "--stems saves only the whole film, remove --from and --to"
        self.assertIn(message, self.render("--stems", "--to", "1", code=2))
        self.engine.assert_not_called()

    def test_composition_has_no_stems(self) -> None:
        touch(Path("reel/page.html"))
        film = {"duration_s": 15, "provider": "hyperframes", "composition": "reel/page.html"}
        touch(self.project / "data/film.json", json.dumps(film).encode())
        with (
            mock.patch.object(HyperframesProvider, "available", return_value=True),
            mock.patch("reelskit.film.hyperframes.render") as draw,
        ):
            self.assertIn("--stems does not work with a composition", self.render("--stems", code=2))
        draw.assert_not_called()


if __name__ == "__main__":
    unittest.main()
