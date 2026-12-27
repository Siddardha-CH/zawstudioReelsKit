import contextlib
import importlib.util
import json
import tempfile
import unittest
import wave
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.project import sfx
from reelskit.project.assets import load_manifest, verify
from reelskit.project.licenses import KIT_LICENSE, read_license
from support import ROOT, touch

HAS_PACKAGES = all(importlib.util.find_spec(name) is not None for name in sfx.PACKAGES)
PROJECT = Path("reel")


class SfxCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def entries(self) -> list[dict[str, Any]]:
        saved: dict[str, list[dict[str, Any]]] = json.loads((PROJECT / sfx.MANIFEST).read_text(encoding="utf-8"))
        return saved["assets"]


class PackageTests(SfxCase):
    def test_missing_packages_are_named_before_anything_is_written(self) -> None:
        with (
            mock.patch("importlib.util.find_spec", side_effect=lambda name: None if name == "scipy" else name),
            self.assertRaisesRegex(RuntimeError, r"^missing packages: scipy\. Run: python -m pip install "),
        ):
            sfx.add("click", 1, PROJECT)
        self.assertFalse(PROJECT.exists())

    def test_the_license_is_the_one_of_the_kit(self) -> None:
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(license_text.startswith(KIT_LICENSE.partition(" ")[0]))
        self.assertIn(sfx.AUTHOR, license_text)
        terms = read_license(KIT_LICENSE)
        self.assertEqual((terms.known, terms.needs_author, terms.commercial_use), (True, False, True))


@unittest.skipUnless(HAS_PACKAGES, "numpy and scipy are not installed")
class AddTests(SfxCase):
    def test_the_effect_is_saved_with_its_license(self) -> None:
        saved = sfx.add("whoosh", 2, PROJECT)
        self.assertEqual(saved.file, PROJECT / "assets/sfx/kit/whoosh-2.wav")
        with wave.open(str(saved.file)) as sound:
            self.assertEqual((sound.getnchannels(), sound.getframerate()), (2, 48000))
            self.assertAlmostEqual(sound.getnframes() / 48000, saved.length_s, delta=0.001)
        self.assertTrue(0.3 < saved.loudest_s < saved.length_s)
        entry = self.entries()[0]
        self.assertEqual(entry["license"], KIT_LICENSE)
        self.assertEqual(entry["source"], "made by reels sfx add whoosh --seed 2")
        self.assertEqual(verify(PROJECT / sfx.FOLDER, load_manifest(PROJECT / sfx.FOLDER)), [])

    def test_every_variant_is_a_file_and_the_same_command_changes_nothing(self) -> None:
        for seed in (1, 2, 1):
            sfx.add("click", seed, PROJECT)
        self.assertEqual([entry["path"] for entry in self.entries()], ["click-1.wav", "click-2.wav"])
        first, second = ((PROJECT / sfx.FOLDER / f"click-{seed}.wav").read_bytes() for seed in (1, 2))
        self.assertNotEqual(first, second)

    def test_a_file_with_other_content_stays(self) -> None:
        own = touch(PROJECT / sfx.FOLDER / "click-1.wav", b"my click")
        with self.assertRaisesRegex(FileExistsError, r"click-1\.wav is another file and stays as it is"):
            sfx.add("click", 1, PROJECT)
        self.assertEqual(own.read_bytes(), b"my click")
        self.assertFalse((PROJECT / sfx.MANIFEST).exists())

    def test_an_entry_keeps_what_a_person_wrote(self) -> None:
        sfx.add("click", 1, PROJECT)
        manifest = PROJECT / sfx.MANIFEST
        changed = self.entries()[0] | {"license": "own work", "sha256": "0" * 64, "note": "used in the intro"}
        manifest.write_text(json.dumps({"assets": [changed]}), encoding="utf-8")
        sfx.add("click", 1, PROJECT)
        entry = self.entries()[0]
        self.assertEqual((entry["license"], entry["note"]), ("own work", "used in the intro"))
        self.assertEqual(verify(manifest.parent, load_manifest(manifest.parent)), [])


if __name__ == "__main__":
    unittest.main()
