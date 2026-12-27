import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit import doctor
from reelskit.cli.app import main
from reelskit.doctor import Finding
from reelskit.motion import render
from reelskit.motion.camera import MotionError

SYSTEMS = ("win32", "darwin", "linux")
FILTER_LIST = " T.. drawtext          V->V       Draw text.\n ... loudnorm          A->A       EBU R128.\n"
TMIX = " TSC tmix              V->V       Mix frames.\n"
ENCODER_LIST = " V....D libx264              H.264\n A....D aac                  AAC\n"


class FfmpegTests(unittest.TestCase):
    def check(self, filters: str, system: str = "linux") -> Finding:
        def run(command: list[str], **_: object) -> mock.Mock:
            return mock.Mock(stdout=filters if "-filters" in command else ENCODER_LIST)

        with mock.patch("reelskit.doctor.subprocess.run", run), mock.patch("shutil.which"):
            return doctor.check_ffmpeg(system)

    def test_complete_build_is_accepted(self) -> None:
        self.assertTrue(self.check(FILTER_LIST + TMIX).ok)

    def test_missing_filter_is_named(self) -> None:
        finding = self.check(FILTER_LIST, "darwin")
        self.assertFalse(finding.ok)
        self.assertIn("no tmix", finding.message)
        self.assertIn("ffmpeg-full", finding.fix)

    def test_missing_program_gives_the_command_for_each_system(self) -> None:
        for system, program in zip(SYSTEMS, ("winget", "brew", "apt"), strict=True):
            with self.subTest(system=system), mock.patch("reelskit.doctor.shutil.which", return_value=None):
                finding = doctor.check_ffmpeg(system)
                self.assertFalse(finding.ok)
                self.assertIn("ffmpeg and ffprobe not found", finding.message)
                self.assertIn(program, finding.fix)


class StabilizeTests(unittest.TestCase):
    def check(self, filters: str, program: str | None = "ffmpeg") -> Finding:
        with (
            mock.patch("reelskit.doctor.subprocess.run", return_value=mock.Mock(stdout=filters)),
            mock.patch("reelskit.doctor.shutil.which", return_value=program),
        ):
            return doctor.check_stabilizing("darwin")

    def test_build_with_both_filters_can_steady_a_clip(self) -> None:
        finding = self.check(" ... vidstabdetect     V->V       A.\n ... vidstabtransform  V->V       B.\n")
        self.assertEqual((finding.ok, finding.message), (True, "ffmpeg can steady shaky clips"))

    def test_missing_filter_is_named_and_no_failure(self) -> None:
        for filters, program, missing in (
            (" ... vidstabdetect     V->V       A.\n", "ffmpeg", "vidstabtransform"),
            ("", None, "vidstabdetect and vidstabtransform"),
        ):
            with self.subTest(missing=missing):
                finding = self.check(filters, program)
                self.assertEqual((finding.ok, finding.optional), (False, True))
                self.assertEqual(finding.message, f"ffmpeg has no {missing}")
                self.assertIn("ffmpeg-full", finding.fix)


class SpeechTests(unittest.TestCase):
    """Captions from a recording need one of two optional ways, so nothing here stops another engine."""

    def test_missing_package_comes_with_the_extra(self) -> None:
        with mock.patch("importlib.util.find_spec", return_value=None):
            finding = doctor.check_speech()
        self.assertFalse(finding.ok)
        self.assertTrue(finding.optional)
        self.assertIn("missing faster-whisper, huggingface_hub", finding.message)
        self.assertIn("[speech]", finding.fix)
        with mock.patch("importlib.util.find_spec"):
            self.assertTrue(doctor.check_speech().ok)

    def test_doctor_says_if_ffmpeg_has_the_whisper_filter(self) -> None:
        for output, ok, message in (
            ("Filter whisper\n  translate <boolean> ..F....A...\n", True, "found, with word times"),
            ("Filter whisper\n", False, "the whisper filter of this ffmpeg has no word times"),
            ("Unknown filter 'whisper'.\n", False, "this build of ffmpeg has no whisper filter"),
        ):
            run = mock.patch("subprocess.run", return_value=mock.Mock(stdout=output))
            with self.subTest(message), run, mock.patch("shutil.which"):
                finding = doctor.check_whisper_filter()
                self.assertEqual((finding.ok, finding.message), (ok, message))
                self.assertTrue(finding.optional)
        with mock.patch("shutil.which", return_value=None):
            self.assertIn("without ffmpeg", doctor.check_whisper_filter().message)


class EnvironmentTests(unittest.TestCase):
    def test_missing_packages_are_named_and_block_the_browser_check(self) -> None:
        with mock.patch("reelskit.doctor.importlib.util.find_spec", return_value=None):
            self.assertIn("numpy, scipy, playwright", doctor.check_packages().message)
            for system in SYSTEMS:
                self.assertFalse(doctor.check_chromium(system).ok)

    def test_motion_install_hint_matches_render_and_install_location(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root / "pyproject.toml").touch()
        self.enterContext(contextlib.chdir(root))
        self.enterContext(mock.patch("importlib.util.find_spec", return_value=None))
        for module, command in (
            (root / "src/reelskit/motion/render.py", 'python -m pip install -e ".[motion]"'),
            (root / "site-packages/reelskit/motion/render.py", 'python -m pip install "zawstudioReelsKit[motion]"'),
        ):
            with self.subTest(module=module), mock.patch.object(render, "__file__", str(module)):
                finding = doctor.check_packages()
                self.assertEqual(finding.fix, command)
                with self.assertRaises(MotionError) as error:
                    render._require_tools()
                self.assertEqual(str(error.exception), f"missing packages: numpy, scipy, playwright. Run: {command}")

    def test_motion_hint_resolves_the_checkout_path(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root / "pyproject.toml").touch()
        (root / "subdir").mkdir()
        self.enterContext(mock.patch.object(Path, "cwd", return_value=root / "subdir" / ".."))
        self.enterContext(mock.patch.object(render, "__file__", str(root / "src/reelskit/motion/render.py")))
        self.assertEqual(render.packages_fix(), 'python -m pip install -e ".[motion]"')
        self.assertEqual(render.packages_fix("scenes"), 'python -m pip install -e ".[scenes]"')

    def test_write_access_leaves_nothing_behind(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertTrue(doctor.check_work_folder(root).ok)
        self.assertEqual(list(root.iterdir()), [])
        self.assertFalse(doctor.check_work_folder(root / "missing").ok)


class VerdictTests(unittest.TestCase):
    def verdict(self, *broken: str) -> tuple[int, str]:
        names = doctor.ENGINES["motion"]
        findings = [Finding(name, name not in broken, "state", f"repair {name}") for name in names]
        with (
            mock.patch.object(doctor, "examine", return_value=findings),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            return main(["doctor"]), output.getvalue()

    def test_every_part_works(self) -> None:
        code, output = self.verdict()
        self.assertEqual(code, 0)
        self.assertIn("[OK] ready engines: ffmpeg, motion", output)
        self.assertNotIn("Fix", output)

    def test_text_films_work_without_the_browser(self) -> None:
        code, output = self.verdict("chromium", "packages")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"ready engines: ffmpeg\n")
        self.assertIn("Fix: repair chromium", output)

    def test_missing_optional_part_is_not_a_failure(self) -> None:
        missing = Finding("hyperframes", False, "not installed", "npm install", optional=True)
        parts = [Finding(name, True, "state") for name in doctor.ENGINES["motion"]]
        with (
            mock.patch.object(doctor, "examine", return_value=[*parts, missing]),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(main(["doctor"]), 0)
        self.assertIn("[--] hyperframes: not installed, optional\n       Install: npm install", output.getvalue())
        self.assertNotIn("FAIL", output.getvalue())

    def test_no_engine_works_without_ffmpeg(self) -> None:
        code, output = self.verdict("ffmpeg")
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] ready engines: none", output)


if __name__ == "__main__":
    unittest.main()
