import contextlib
import io
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from reelskit.cli.app import main
from reelskit.delivery.loop_preview import MARK
from reelskit.project import workspace
from reelskit.project.assets import (
    AssetRecord,
    load_manifest,
    safe_relative_path,
    save_manifest,
    scan,
    skipped,
    suggested_folders,
    verify,
)
from reelskit.schema import SpecError
from support import touch


class AssetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.font = touch(self.root / "fonts" / "a.ttf")

    def test_path_traversal_is_rejected(self) -> None:
        for path in ("../secret.ttf", "/etc/passwd", "C:/x.ttf", "a/../../b"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_relative_path(path)

    def test_missing_license_and_changed_file_are_reported(self) -> None:
        problems = "\n".join(verify(self.root, [AssetRecord("font-a", "font", "fonts/a.ttf", "0" * 64)]))
        self.assertIn("missing license", problems)
        self.assertIn("SHA-256 does not match", problems)

    def test_scan_keeps_metadata_from_the_manifest(self) -> None:
        save_manifest(self.root, [AssetRecord("mine", "font", "fonts/a.ttf", "0" * 64, license="OFL-1.1")])
        records = scan(self.root).records
        self.assertEqual((records[0].id, records[0].license), ("mine", "OFL-1.1"))
        self.assertEqual(verify(self.root, records), [])

    def save_entries(self, *paths: str, content: bytes = b"song") -> list[AssetRecord]:
        """Write entries as after a scan and filled in by hand. The files themselves are not created."""
        sha, kinds = sha256(content).hexdigest(), {"music": "music", "photos": "photo"}
        records = [
            AssetRecord(f"id-{path}", kinds[path.split("/")[0]], path, sha, f"CC-{path}", "me", ("calm",))
            for path in paths
        ]
        save_manifest(self.root, [*load_manifest(self.root), *records])
        return records

    def test_a_renamed_or_moved_file_keeps_its_entry(self) -> None:
        for path in ("music/theme.mp3", "music/2026/song.mp3"):
            with self.subTest(path=path):
                self.save_entries("music/song.mp3")
                file = touch(self.root / path, b"song")
                result = scan(self.root)
                record = next(record for record in result.records if record.path == path)
                self.assertEqual((record.id, record.license), ("id-music/song.mp3", "CC-music/song.mp3"))
                self.assertEqual((record.source, record.tags), ("me", ("calm",)))
                self.assertEqual(result[1:], ([("music/song.mp3", path)], [], []))
                file.unlink()
                (self.root / "manifest.json").unlink()

    def test_a_file_moved_to_another_folder_gets_its_kind_and_keeps_the_id(self) -> None:
        self.save_entries("photos/logo.png")
        touch(self.root / "brand" / "logo.png", b"song")
        record = scan(self.root).records[0]
        self.assertEqual((record.id, record.kind, record.path), ("id-photos/logo.png", "brand", "brand/logo.png"))

    def test_a_copy_next_to_the_original_is_a_new_entry(self) -> None:
        original = self.save_entries("music/song.mp3")[0]
        for name in ("a-copy.mp3", "song.mp3"):
            touch(self.root / "music" / name, b"song")
        result = scan(self.root)
        records = {record.path: record for record in result.records}
        self.assertEqual(records["music/song.mp3"], original)
        self.assertEqual((records["music/a-copy.mp3"].id, records["music/a-copy.mp3"].notes), ("music-a-copy", {}))
        self.assertEqual(result.moved, [])

    def test_a_new_file_at_the_old_path_does_not_get_the_license(self) -> None:
        self.save_entries("music/song.mp3")
        touch(self.root / "music" / "theme.mp3", b"song")
        touch(self.root / "music" / "song.mp3", b"another song")
        result = scan(self.root)
        records = {record.path: record for record in result.records}
        self.assertEqual(records["music/theme.mp3"].license, "CC-music/song.mp3")
        self.assertEqual((records["music/song.mp3"].id, records["music/song.mp3"].notes), ("music-song", {}))
        self.assertEqual(result.moved, [("music/song.mp3", "music/theme.mp3")])

    def test_an_entry_goes_when_another_known_file_takes_its_path(self) -> None:
        self.save_entries("music/song.mp3")
        replaced = self.save_entries("music/theme.mp3", content=b"old theme")
        touch(self.root / "music" / "theme.mp3", b"song")
        result = scan(self.root)
        self.assertEqual([record.license for record in result.records], ["", "CC-music/song.mp3"])
        self.assertEqual(result[1:], ([("music/song.mp3", "music/theme.mp3")], [], replaced))

    def test_entries_with_the_same_content_prefer_the_file_name(self) -> None:
        first, second = self.save_entries("music/intro.mp3", "music/loop.mp3")
        touch(self.root / "music" / "2026" / "loop.mp3", b"song")
        result = scan(self.root)
        self.assertEqual(result.moved, [(second.path, "music/2026/loop.mp3")])
        self.assertEqual(result.missing, [first])
        touch(self.root / "music" / "opening.mp3", b"song")
        self.assertEqual(
            scan(self.root).moved, [(second.path, "music/2026/loop.mp3"), (first.path, "music/opening.mp3")]
        )

    def test_only_an_entry_filled_in_by_hand_outlives_its_file(self) -> None:
        filled = self.save_entries("music/song.mp3")[0]
        empty = AssetRecord("music-empty", "music", "music/empty.mp3", "0" * 64)
        sourced = AssetRecord("music-song", "music", "music/sourced.mp3", "1" * 64, source="me")
        save_manifest(self.root, [filled, empty, sourced])
        touch(self.root / "music" / "song.wav", b"new")
        result = scan(self.root)
        self.assertEqual(result[1:], ([], [filled, sourced], [empty]))
        self.assertEqual([record.id for record in result.records], ["font-a", "music-song-wav", filled.id, sourced.id])
        problems = verify(self.root, result.records, require_files=False)
        self.assertFalse([problem for problem in problems if filled.id in problem])
        save_manifest(self.root, result.records)
        touch(self.root / "music" / "song.mp3", b"song")
        again = scan(self.root)
        self.assertIn(filled, again.records)
        self.assertEqual(again[1:], ([], [sourced], []))

    def test_scan_keeps_fields_that_a_person_added(self) -> None:
        self.enterContext(contextlib.chdir(self.root))
        touch(workspace.ASSETS / "fonts" / "a.ttf")
        entry = {"id": "mine", "kind": "font", "path": "fonts/a.ttf", "sha256": "0"}
        added = {"license": "OFL-1.1", "author": "Zoë", "extra": {"paid": True}}
        content = json.dumps({"note": "ask first", "assets": [entry | added]}).encode()
        path = touch(workspace.ASSETS / "manifest.json", content)
        for _ in range(2):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["assets", "scan"]), 0)
            manifest = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((manifest["note"], manifest["version"]), ("ask first", 1))
            self.assertEqual({name: manifest["assets"][0][name] for name in added}, added)

    def test_files_with_the_same_name_get_unique_ids(self) -> None:
        for name in ("logo.svg", "logo.png", "dark/logo.png", "light/logo.png", "logo"):
            touch(self.root / "brand" / name)
        self.font.unlink()
        records = scan(self.root).records
        self.assertEqual(len({record.id for record in records}), 5)
        self.assertEqual(verify(self.root, records), [])
        save_manifest(self.root, records)
        self.assertEqual(scan(self.root).records, records)

    def test_a_new_file_never_takes_an_id_from_the_manifest(self) -> None:
        touch(self.root / "brand" / "logo.svg")
        save_manifest(self.root, scan(self.root).records)
        touch(self.root / "brand" / "logo.png")
        ids = {record.path: record.id for record in scan(self.root).records}
        self.assertEqual((ids["brand/logo.svg"], ids["brand/logo.png"]), ("brand-logo", "brand-logo-png"))

    def test_repeated_ids_from_an_older_manifest_are_repaired(self) -> None:
        paths = ("brand/logo.png", "brand/logo.svg")
        for path in paths:
            touch(self.root / path)
        self.font.unlink()
        save_manifest(self.root, [AssetRecord("brand-logo", "brand", path, "", source="me") for path in paths])
        records = scan(self.root).records
        self.assertEqual([record.id for record in records], ["brand-logo", "brand-logo-svg"])
        self.assertEqual([record.source for record in records], ["me", "me"])

    def test_missing_files_are_optional_in_clean_clones(self) -> None:
        save_manifest(self.root, [AssetRecord("mine", "font", "fonts/a.ttf", "0" * 64, license="OFL-1.1")])
        records = scan(self.root).records
        self.font.unlink()
        self.assertEqual(verify(self.root, records), ["mine: missing file fonts/a.ttf"])
        self.assertEqual(verify(self.root, records, require_files=False), [])

    def test_manifest_round_trip(self) -> None:
        records = [AssetRecord("copy-1", "copy", "copy/a.txt", "f" * 64, tags=("hook",))]
        save_manifest(self.root, records)
        self.assertEqual(load_manifest(self.root), records)

    def test_system_and_dot_files_are_skipped_and_pruned_from_old_manifest(self) -> None:
        for rel in (
            "fonts/.DS_Store",
            "fonts/.gitkeep",
            "fonts/.cache/x.ttf",
            "photos/Thumbs.db",
            "photos/desktop.ini",
        ):
            touch(self.root / rel)
        save_manifest(
            self.root,
            [
                AssetRecord("font-.ds_store", "font", "fonts/.DS_Store", "0" * 64),
                AssetRecord("font-cached", "font", "fonts/.cache/x.ttf", "0" * 64),
                AssetRecord("photo-thumbs", "photo", "photos/Thumbs.db", "0" * 64),
            ],
        )
        records = scan(self.root).records
        self.assertEqual([record.path for record in records], ["fonts/a.ttf"])

    def test_preview_of_a_loop_is_not_material(self) -> None:
        for name in ("video/take.loop.mp4", "other/take.loop.mp4"):
            touch(self.root / name, MARK.encode())
        touch(self.root / "video" / "own.loop.mp4")
        self.assertEqual([record.path for record in scan(self.root).records], ["fonts/a.ttf", "video/own.loop.mp4"])
        self.assertEqual(skipped(self.root), [])

    def test_files_outside_the_known_folders_are_listed(self) -> None:
        outside = ("font/b.ttf", "loose.png", "pictures/2026/a.png", "pictures/manifest.json")
        system = (
            ".DS_Store",
            ".cache/x.png",
            "Thumbs.db",
            "manifest.json",
            "pictures/.hidden.png",
            "pictures/desktop.ini",
        )
        for name in (*outside, *system, "photos/a.png", "photos/pictures/b.png"):
            touch(self.root / name)
        (self.root / "empty").mkdir()
        self.assertEqual([path.as_posix() for path in skipped(self.root)], list(outside))

    def test_a_known_folder_in_other_letter_case_counts_when_the_system_reads_it(self) -> None:
        touch(self.root / "Photos" / "a.png")
        read = (self.root / "photos" / "a.png").exists()
        self.assertEqual([path.as_posix() for path in skipped(self.root)], [] if read else ["Photos/a.png"])

    def test_the_suggested_folder_fits_the_file_type(self) -> None:
        for name, folders in (
            ("font/a.TTF", ("fonts",)),
            ("songs/a.mp3", ("music",)),
            ("pictures/a.png", ("photos", "brand")),
            ("clips/a.mov", ("video",)),
            ("icons/a.lottie", ("animations",)),
            ("notes.txt", ("animations", "brand", "copy", "fonts", "music", "photos", "video")),
        ):
            with self.subTest(name=name):
                self.assertEqual(suggested_folders(Path(name)), folders)

    def test_damaged_manifests_name_the_file_the_entry_and_the_field(self) -> None:
        entry = '{"id": "a", "kind": "copy", "path": "copy/a.txt", "sha256": "f", "tags": null}'
        cases = {
            "[]": "manifest.json: must hold a JSON object",
            '{"assets": [1]}': "manifest.json: assets item 1 must be an object",
            '{"assets": null}': "manifest.json: assets must be a list",
            '{"assets": [' + entry + "]}": "manifest.json: assets item 1: tags must be a list of text",
            '{"assets": [\n': "manifest.json: invalid JSON",
            '{"assets": [{"id": "a"}]}': "manifest.json: assets item 1: missing field kind",
        }
        for content, message in cases.items():
            with self.subTest(content=content):
                (self.root / "manifest.json").write_text(content, encoding="utf-8")
                with self.assertRaises(SpecError) as caught:
                    load_manifest(self.root)
                self.assertIn(message, str(caught.exception))

    def test_every_damaged_entry_is_reported(self) -> None:
        (self.root / "manifest.json").write_text('{"assets": [1, {"id": "b"}]}', encoding="utf-8")
        with self.assertRaises(SpecError) as caught:
            load_manifest(self.root)
        self.assertEqual(caught.exception.problems[0], "manifest.json: assets item 1 must be an object")
        self.assertIn("manifest.json: assets item 2: missing field kind", caught.exception.problems)


if __name__ == "__main__":
    unittest.main()
