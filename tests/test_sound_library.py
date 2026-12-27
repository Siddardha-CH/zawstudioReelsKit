import re
import subprocess
import sys
import unittest

from reelskit.sound.library import EFFECTS, SWELLING
from support import ROOT


class LibraryTests(unittest.TestCase):
    def test_the_skill_has_a_moment_for_every_effect(self) -> None:
        skill = (ROOT / ".agents/skills/reel-sound-design/SKILL.md").read_text(encoding="utf-8")
        table = skill.partition("## Moment and matching effect")[2].partition("\n## ")[0]
        rows = re.findall(r"^\| [^|]+ \| `([a-z]+)` \| [^|]+ \|$", table, re.MULTILINE)
        self.assertEqual(rows, list(EFFECTS))
        self.assertEqual(len(rows), 20)

    def test_effects_that_swell_are_in_the_list(self) -> None:
        self.assertLess(SWELLING, EFFECTS.keys())

    def test_the_list_needs_no_optional_package(self) -> None:
        code = "import sys, reelskit.cli.sfx; print('numpy' in sys.modules, 'scipy' in sys.modules)"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "False False")


if __name__ == "__main__":
    unittest.main()
