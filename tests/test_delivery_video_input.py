import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from live_support import DASH_LIST
from reelskit.delivery import loop, picture_check, review_page
from reelskit.delivery.footage import Clip
from reelskit.delivery.loop import Loop
from reelskit.delivery.video_input import (
    CONTAINERS,
    PICTURE_FORMATS,
    SOUND_FORMATS,
    picture_input,
    sound_input,
    video_input,
)
from reelskit.film.ducking import _loudness
from reelskit.film.soundtrack import _length, has_sound
from reelskit.project import versions
from reelskit.project.picture_match import fingerprints
from reelskit.project.timeline import found_changes
from reelskit.sound.levels import measure
from reelskit.sound.loudness import analyse

HAS_NUMPY = importlib.util.find_spec("numpy") is not None

if TYPE_CHECKING or HAS_NUMPY:
    from reelskit.delivery import flashing
    from reelskit.sound.beats import read_mono


class VideoInputTests(unittest.TestCase):
    def test_limits_stand_before_the_file_that_they_apply_to(self) -> None:
        for arguments, formats in (
            (video_input(Path("clip.mp4")), CONTAINERS),
            (sound_input(Path("clip.mp4")), SOUND_FORMATS),
            (picture_input(Path("clip.mp4")), PICTURE_FORMATS),
        ):
            self.assertEqual(arguments[-2:], ["-i", "clip.mp4"])
            options = dict(zip(arguments[:-2:2], arguments[1:-2:2], strict=True))
            self.assertEqual(options, {"-format_whitelist": ",".join(formats), "-protocol_whitelist": "file"})

    def test_formats_that_open_other_files_are_not_accepted(self) -> None:
        self.assertLessEqual({"mov", "matroska", "webm", "avi"}, set(CONTAINERS))
        self.assertLessEqual({*CONTAINERS, "wav", "mp3", "aac", "flac"}, set(SOUND_FORMATS))
        self.assertLessEqual({"image2", "png_pipe", "webp_pipe"}, set(PICTURE_FORMATS))
        lists = {"hls", "applehttp", "dash", "concat", "concatf", "sdp", "rtsp", "imf", "avisynth", "vobsub"}
        self.assertEqual(lists & {*SOUND_FORMATS, *PICTURE_FORMATS}, set())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not installed")
class OpenedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def make(self, name: str, source: str, *options: str) -> Path:
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, *options, str(self.folder / name)]
        subprocess.run(command, check=True)
        return self.folder / name

    def sound(self, name: str, *options: str) -> Path:
        return self.make(name, "sine=duration=2", *options)

    def test_usual_pictures_are_read(self) -> None:
        for name in ("a.png", "a.jpg", "a.webp", "a.gif", "a.bmp", "a.tiff", "a.avif"):
            with self.subTest(name):
                file = self.make(name, "testsrc2=size=64x64", "-frames:v", "1")
                self.assertIsNotNone(fingerprints([file])[file])

    def test_list_with_the_name_of_a_picture_stays_closed(self) -> None:
        picture = self.make("good.mp4", "testsrc2=size=64x64:duration=1", "-movflags", "+faststart+dash")
        self.assertIsNotNone(fingerprints([picture])[picture])
        file = self.folder / "photo.png"
        file.write_text(DASH_LIST.format("good.mp4"), encoding="utf-8")
        self.assertIsNone(fingerprints([file])[file])

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_list_with_the_name_of_a_film_stays_closed(self) -> None:
        self.make("good.mp4", "testsrc2=size=64x64:duration=1", "-movflags", "+faststart+dash")
        file = self.folder / "film.mp4"
        file.write_text(DASH_LIST.format("good.mp4"), encoding="utf-8")
        readers: tuple[Callable[[], object], ...] = (
            lambda: picture_check._analyse(file),
            lambda: list(flashing._read(file, 25)),
            lambda: review_page._encode(file, Clip(file.name, 64, 64, 1, 25, None), self.folder / "small.mp4"),
            lambda: found_changes(file),
            lambda: loop._picture_changes(file, 25),
            lambda: loop._picture_start(file),
            lambda: loop.save_preview(Loop(file, 64, 64, 25, 25, "smooth", "none"), self.folder / "film.loop.mp4"),
        )
        for read in readers:
            with self.assertRaises((RuntimeError, ValueError)):
                read()
        self.assertEqual(flashing._stream_values(file, "v", "codec_name"), [])
        self.assertIsNone(versions._length(file))

    def test_usual_sound_files_are_read(self) -> None:
        for name in ("a.wav", "a.mp3", "a.m4a", "a.aac", "a.flac", "a.ogg", "a.aiff", "a.mka", "a.w64", "a.au"):
            with self.subTest(name):
                file = self.sound(name)
                self.assertTrue(has_sound(file))
                self.assertAlmostEqual(_length(file), 2, delta=0.2)
                self.assertAlmostEqual(analyse(file).integrated, _loudness(file, "anull"), delta=0.1)

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_playlist_with_the_name_of_a_sound_file_stays_closed(self) -> None:
        self.sound("good.mp4", "-movflags", "+faststart+dash")
        file = self.folder / "song.mp3"
        file.write_text(DASH_LIST.format("good.mp4").replace("video/mp4", "audio/mp4"), encoding="utf-8")
        self.assertFalse(has_sound(file))
        readers: tuple[tuple[type[Exception], Callable[[], object]], ...] = (
            (ValueError, lambda: _length(file)),
            (RuntimeError, lambda: analyse(file)),
            (RuntimeError, lambda: _loudness(file, "anull")),
            (RuntimeError, lambda: measure(file, 1)),
            (ValueError, lambda: read_mono(file, 0, 1)),
        )
        for error, read in readers:
            with self.assertRaises(error):
                read()


if __name__ == "__main__":
    unittest.main()
