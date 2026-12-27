import contextlib
import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.output import replacing, require_unused
from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.film import ffmpeg, hyperframes
from reelskit.film.spec import FilmSpec
from reelskit.motion import render as motion
from reelskit.motion.spec import MotionSpec
from support import FONT, film_spec, touch

OLD, NEW = b"old film", b"new film"


class OutputTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(mock.patch("reelskit.delivery.output.PATIENCE_S", 0.2))
        self.enterContext(mock.patch("reelskit.work_folder.REMOVE_ATTEMPTS", 3))
        self.film = touch(self.root / "out/film.mp4", OLD)

    def assert_only_film(self, content: bytes) -> None:
        self.assertEqual({file.name: file.read_bytes() for file in self.film.parent.iterdir()}, {"film.mp4": content})


class ReplacingTests(OutputTestCase):
    def test_finished_film_replaces_the_old_one(self) -> None:
        with replacing(Path("out/film.mp4")) as target:
            hidden = target.parent
            self.assertEqual((hidden.parent, hidden.name[0], target.name), (self.film.parent, ".", "film.mp4"))
            target.write_bytes(NEW)
            self.assertEqual(self.film.read_bytes(), OLD)
        self.assert_only_film(NEW)

    def test_two_renders_of_one_film_do_not_share_a_file(self) -> None:
        with replacing(self.film) as first, replacing(self.film) as second:
            self.assertNotEqual(first, second)
            for target in (first, second):
                target.write_bytes(NEW)
        self.assert_only_film(NEW)

    def test_missing_folder_is_created(self) -> None:
        out = self.root / "new/folder/film.mp4"
        with replacing(out) as target:
            target.write_bytes(NEW)
        self.assertEqual(out.read_bytes(), NEW)

    def test_error_and_stop_keep_the_old_film(self) -> None:
        for problem in (RuntimeError, KeyboardInterrupt, SystemExit):
            with self.subTest(problem=problem.__name__):
                with self.assertRaises(problem), replacing(self.film) as target:
                    target.write_bytes(b"half")
                    raise problem
                self.assert_only_film(OLD)

    def test_missing_new_film_keeps_the_old_one(self) -> None:
        with self.assertRaises(FileNotFoundError), replacing(self.film):
            pass
        self.assert_only_film(OLD)

    def test_file_held_by_a_dying_process_is_removed_a_moment_later(self) -> None:
        unlink = Path.unlink
        refusals = [PermissionError(), PermissionError()]

        def busy(file: Path, missing_ok: bool = False) -> None:
            if refusals:
                raise refusals.pop()
            unlink(file, missing_ok)

        with (
            mock.patch.object(Path, "unlink", busy),
            self.assertRaises(KeyboardInterrupt),
            replacing(self.film) as target,
        ):
            target.write_bytes(b"half")
            raise KeyboardInterrupt
        self.assert_only_film(OLD)

    def test_file_that_stays_busy_does_not_hide_the_reason(self) -> None:
        with (
            mock.patch.object(Path, "unlink", side_effect=PermissionError),
            self.assertRaises(KeyboardInterrupt),
            replacing(self.film),
        ):
            raise KeyboardInterrupt

    def test_protected_film_is_refused_before_the_work(self) -> None:
        self.film.chmod(0o444)
        self.addCleanup(self.film.chmod, 0o644)
        if os.access(self.film, os.W_OK):
            self.skipTest("this user may write to protected files")
        self.assert_refused_before_the_work()

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to replace an open file")
    def test_film_open_in_a_player_is_refused_before_the_work(self) -> None:
        with self.film.open("rb"):
            self.assert_refused_before_the_work()

    def assert_refused_before_the_work(self) -> None:
        work = mock.Mock()
        refused = self.assertRaisesRegex(PermissionError, r"cannot replace .*film\.mp4: close the program")
        with refused, replacing(self.film):
            work()
        work.assert_not_called()
        self.assert_only_film(OLD)

    def test_film_opened_during_the_work_is_explained_and_kept(self) -> None:
        with (
            mock.patch.object(Path, "replace", side_effect=PermissionError),
            self.assertRaisesRegex(PermissionError, r"cannot replace .*film\.mp4: close the program"),
            replacing(self.film) as target,
        ):
            target.write_bytes(NEW)
        self.assert_only_film(OLD)


class UsedFileTests(OutputTestCase):
    def test_file_of_the_film_is_not_replaced(self) -> None:
        other = touch(self.root / "work/clip.mp4")
        for files in ([self.film], [other, Path("out/../out/film.mp4")]):
            with self.subTest(files=files), self.assertRaisesRegex(ValueError, "the film uses .*Choose another --out"):
                require_unused(Path("out/film.mp4"), files)

    def test_other_and_missing_files_are_not_in_the_way(self) -> None:
        other = touch(self.root / "work/clip.mp4")
        for out in (self.film, self.root / "out/new.mp4"):
            with self.subTest(out=out.name):
                require_unused(out, [other, self.root / "none.mp4"])


class EngineTests(OutputTestCase):
    """Runs the last step of every engine with a stand-in for ffmpeg."""

    def setUp(self) -> None:
        super().setUp()
        touch(self.root / FONT)
        self.enterContext(mock.patch("shutil.which", return_value="ffmpeg"))
        for name in ("_capture", "_require_length"):
            self.enterContext(mock.patch.object(hyperframes, name))
        self.enterContext(mock.patch.object(hyperframes, "has_sound", return_value=False))
        self.enterContext(mock.patch.object(motion, "_require_tools"))
        self.enterContext(mock.patch.object(motion, "read_cues", return_value=()))
        self.enterContext(mock.patch.object(motion, "_capture", return_value=[]))
        self.enterContext(mock.patch.object(motion, "_ffmpeg", self.started))

    @staticmethod
    @contextlib.contextmanager
    def started(command: list[str], stdin: int | None = None, folder: Path | None = None) -> Iterator[mock.Mock]:
        """Stand in for a running ffmpeg of the animation engine with the program of the other engines."""
        process = mock.Mock(returncode=subprocess.run(command, stdin=stdin, cwd=folder, check=False).returncode)
        process.communicate.return_value = (None, b"disk full")
        yield process

    def engines(self) -> dict[str, Callable[[Path], Path]]:
        size, quality = SIZES["720p"], QUALITIES["draft"]
        page = FilmSpec.from_dict({"duration_s": 4, "composition": "film/index.html"})
        animation = MotionSpec(page="film/index.html", duration=4)
        return {
            "ffmpeg": lambda out: ffmpeg.render(film_spec(), self.root, out, size, quality),
            "hyperframes": lambda out: hyperframes.render(page, self.root, out, size, quality),
            "motion": lambda out: motion.render(animation, self.root, out, size=size, quality=quality),
        }

    def run_engines(self, ffmpeg_program: Callable[..., Any], problem: type[BaseException] | None, left: bytes) -> None:
        for name, render in self.engines().items():
            for out in (self.film, Path("out/film.mp4")):
                with self.subTest(engine=name, out="relative" if out != self.film else "absolute"):
                    self.film.write_bytes(OLD)
                    expected = self.assertRaises(problem) if problem else contextlib.nullcontext()
                    with mock.patch("subprocess.run", side_effect=ffmpeg_program) as run, expected:
                        self.assertEqual(render(out).resolve(), self.film)
                    self.assertTrue(Path(run.call_args.args[0][-1]).is_absolute())
                    self.assert_only_film(left)

    def test_new_film_replaces_the_old_one(self) -> None:
        def finish(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            Path(command[-1]).write_bytes(NEW)
            return subprocess.CompletedProcess(command, 0, "", "")

        self.run_engines(finish, None, NEW)

    def test_old_film_survives_an_error(self) -> None:
        def fail(command: list[str], **options: Any) -> subprocess.CompletedProcess[Any]:
            Path(command[-1]).write_bytes(b"half")
            return subprocess.CompletedProcess(command, 1, "", "disk full" if options.get("text") else b"disk full")

        self.run_engines(fail, RuntimeError, OLD)

    def test_old_film_survives_a_stop(self) -> None:
        def stop(command: list[str], **_: Any) -> None:
            Path(command[-1]).write_bytes(b"half")
            raise KeyboardInterrupt

        self.run_engines(stop, KeyboardInterrupt, OLD)


if __name__ == "__main__":
    unittest.main()
