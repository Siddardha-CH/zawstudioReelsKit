import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit.film.soundtrack import Track
from reelskit.film.stems import saving, stem_files
from support import touch

VOICE = Track(Path("voice.wav"), "volume=1.00dB", "voice")
MUSIC = Track(Path("song.wav"), "anull", "music")
BELL = Track(Path("bell.wav"), "adelay=480S:all=1", "effect")
CLIP = Track(Path("walk.wav"), "volume=0.5", "clip")


class StemCase(unittest.TestCase):
    """Renders with a fake ffmpeg, which saves its own command as the finished file."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.film = self.folder / "film.mp4"
        self.enterContext(mock.patch("subprocess.run", side_effect=self.ffmpeg))
        self.broken = ""

    def ffmpeg(self, command: list[str], **_: Any) -> CompletedProcess[str]:
        touch(Path(command[-1]), json.dumps(command).encode())
        failed = bool(self.broken) and self.broken in command[-1]
        return CompletedProcess(command, int(failed), "", "no space left" if failed else "")

    def save(self, track: Track | None, duration: float = 2) -> list[str]:
        """Return what a render of one film saved."""
        with saving(self.film, stem_files(self.film), duration) as stems:
            stems.save(track)
            self.assertEqual([file.name for file in self.folder.glob("[!.]*") if file != self.film], [])
        return stems.saved

    def command(self, name: str) -> list[str]:
        found: list[str] = json.loads((self.folder / name).read_bytes())
        return found

    def graph(self, name: str) -> str:
        command = self.command(name)
        return command[command.index("-filter_complex") + 1]


class StemTests(StemCase):
    def test_every_role_gets_a_file_as_long_as_the_film(self) -> None:
        mix = Track(Path("mix.wav"), "anull", sources=(VOICE, MUSIC, BELL, BELL, CLIP))
        self.assertEqual(self.save(mix, 2.1), ["voice", "music", "effect", "clip", "no-music"])
        for role, inputs in (("voice", ["voice.wav"]), ("music", ["song.wav"]), ("effect", ["bell.wav"] * 2)):
            command, graph = self.command(f"film.{role}.wav"), self.graph(f"film.{role}.wav")
            with self.subTest(role):
                self.assertEqual([command[index + 1] for index, part in enumerate(command) if part == "-i"], inputs)
                self.assertIn("pcm_f32le", command)
                self.assertTrue(graph.endswith("apad=whole_len=100800,atrim=end_sample=100800"), graph)
        self.assertIn("[0:a:0]volume=1.00dB[t0]", self.graph("film.voice.wav"))

    def test_film_with_one_sound_has_one_stem(self) -> None:
        self.assertEqual(self.save(VOICE), ["voice"])
        self.assertEqual([file.name for file in self.folder.iterdir()], ["film.voice.wav"])

    def test_film_without_music_keeps_its_picture_and_the_other_sounds(self) -> None:
        self.save(Track(Path("mix.wav"), "anull", sources=(VOICE, MUSIC, BELL)))
        command = self.command("film.no-music.mp4")
        self.assertEqual(command[command.index("-i") + 1], str(self.film))
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertIn("alimiter=limit=0.7499", command[command.index("-af") + 1])
        self.assertIn("1:a:0", command)

    def test_film_with_only_music_becomes_silent(self) -> None:
        self.assertEqual(self.save(MUSIC), ["music", "no-music"])
        self.assertNotIn("1:a:0", self.command("film.no-music.mp4"))

    def test_film_without_separate_sounds_is_explained(self) -> None:
        for track, message in (
            (None, "the film has no sound of its own, so there are no stems to save"),
            (Track(Path("score.wav"), "anull"), r"compose\(\) returns one finished sound, .+ Return a dictionary"),
        ):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.save(track)
            self.assertEqual([*self.folder.iterdir()], [])

    def test_failed_render_leaves_the_old_files(self) -> None:
        old = touch(self.folder / "film.voice.wav", b"old")
        with (
            self.assertRaisesRegex(RuntimeError, "the browser stopped"),
            saving(self.film, stem_files(self.film), 2) as stems,
        ):
            stems.save(VOICE)
            raise RuntimeError("the browser stopped")
        self.assertEqual(([*self.folder.iterdir()], old.read_bytes()), ([old], b"old"))

    def test_failure_of_ffmpeg_leaves_no_file(self) -> None:
        for self.broken in ("music.wav", "no-music.mp4"):
            with self.subTest(self.broken), self.assertRaisesRegex(RuntimeError, "ffmpeg failed: no space left"):
                self.save(MUSIC)
            self.assertEqual([*self.folder.iterdir()], [])


if __name__ == "__main__":
    unittest.main()
