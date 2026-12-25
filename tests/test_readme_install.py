import contextlib
import html
import io
import re
import tempfile
import unittest

from reelskit import doctor
from reelskit.cli.app import main
from reelskit.motion.camera import CHROMIUM_FIX
from reelskit.motion.render import PACKAGES_FIX
from support import ROOT, load_script

readme_install = load_script("readme_install")
REPOSITORY = "https://github.com/zawstudiodev/zawstudioReelsKit"


class ReadmeInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_every_system_installs_programs_and_renders_the_sample(self) -> None:
        for system in readme_install.HEADINGS:
            with self.subTest(system=system):
                programs = " ".join(readme_install.commands(self.readme, system, "programs")).lower()
                project = readme_install.commands(self.readme, system, "project")
                self.assertIn("ffmpeg", programs)
                self.assertIn("python", programs)
                self.assertIn('pip install -e ".[motion]"', " ".join(project))
                self.assertIn("reels render templates/project", project[-1])

    def test_every_system_ends_the_installation_with_the_doctor(self) -> None:
        for system, heading in readme_install.HEADINGS.items():
            with self.subTest(system=system):
                block = readme_install.code_block(self.readme, heading)
                self.assertEqual(block.splitlines()[-1], "reels doctor")

    def test_the_doctor_gives_the_commands_from_the_readme(self) -> None:
        for system, key in (("windows", "win32"), ("macos", "darwin"), ("linux", "linux")):
            block = readme_install.code_block(self.readme, readme_install.HEADINGS[system])
            fixes = (doctor.PYTHON_FIX[key], doctor.FFMPEG_FIX[key], CHROMIUM_FIX[key], PACKAGES_FIX)
            for fix in fixes:
                with self.subTest(system=system, fix=fix):
                    self.assertLessEqual(set(fix.replace("&&", "").split()), set(block.split()))

    def test_first_film_has_the_same_steps_as_the_message_after_init(self) -> None:
        section = self.readme.partition("\n### Your first film\n")[2].partition("\n## ")[0]
        create, render = readme_install.code_block(self.readme, "### Your first film").splitlines()
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(create.split()[1:]), 0)
        commands = re.findall(r"`(reels (?!doctor)[^`]+)`", output.getvalue())
        self.assertEqual(commands, [render, *re.findall(r"`(reels [^`]+)`", section)])
        for name in ("brief.md", "film/"):
            self.assertIn(name, output.getvalue())
            self.assertIn(f"`{name}`", section)

    def test_the_site_installs_the_kit_like_the_readme(self) -> None:
        page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        shown = html.unescape(page.partition("<pre><code>")[2].partition("</code></pre>")[0]).splitlines()
        project = readme_install.code_block(self.readme, "### Windows").partition("\n\n")[2].splitlines()
        self.assertEqual(shown[2 : 2 + len(project)], project)
        links = re.findall(r'href="(https://github\.com/[^"]*)"', page)
        self.assertEqual({link.partition("#")[0] for link in links}, {REPOSITORY})

    def test_windows_stops_at_the_first_failed_command(self) -> None:
        for line in readme_install.commands(self.readme, "windows", "project"):
            self.assertTrue(line.startswith("call ") and line.endswith("|| exit /b 1"))

    def test_questions_are_answered(self) -> None:
        self.assertEqual(readme_install.unattended("sudo apt install ffmpeg"), "sudo apt install -y ffmpeg")
        self.assertIn("--accept-package-agreements", readme_install.unattended("winget install Gyan.FFmpeg"))

    def test_block_of_another_section_is_not_used(self) -> None:
        with self.assertRaisesRegex(ValueError, "### Linux"):
            readme_install.code_block("\n### Linux\n\n## Commands\n\n```sh\nls\n```\n", "### Linux")


if __name__ == "__main__":
    unittest.main()
