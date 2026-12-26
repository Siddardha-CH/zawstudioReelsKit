from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from reelskit.cli import asset_report, console
from reelskit.cli.arguments import Commands
from reelskit.project import assets, workspace


def _folder_list(names: Sequence[str], link: str) -> str:
    *rest, last = (f"{name}/" for name in names)
    return f"{', '.join(rest)} {link} {last}" if rest else last


def _warn_about_skipped_files() -> None:
    files = assets.skipped(Path.cwd() / workspace.ASSETS)
    for file in files:
        console.warning(f"skipped {file.as_posix()}, move it to {_folder_list(assets.suggested_folders(file), 'or')}")
    if files:
        count = "1 file has" if len(files) == 1 else f"{len(files)} files have"
        console.warning(
            f"{count} no entry, because the scan reads only {_folder_list(assets.scanned_folders(), 'and')}"
        )


def _verify(_: argparse.Namespace) -> int:
    root = Path.cwd() / workspace.ASSETS
    records = assets.load_manifest(root)
    console.provide(entries=len(records))
    return console.report(assets.verify(root, records), f"assets: {len(records)} entries match the manifest")


def _notes(record: assets.AssetRecord) -> str:
    return "; ".join(f"{name}: {value}" for name, value in record.notes.items())


def _report_changes(result: assets.ScanResult) -> None:
    for old, new in result.moved:
        console.success(f"moved: {old} -> {new}")
    for record in result.removed:
        if record.notes:
            console.warning(
                f"removed the old entry of {record.path} ({_notes(record)}), another entry has this file now"
            )
        else:
            console.success(f"removed: {record.path}")
    for record in result.missing:
        console.warning(
            f"the scan did not find {record.path}, and no new file has the same content. "
            f"Its entry stays in {assets.MANIFEST_NAME} ({_notes(record)}): put the file back or delete the entry"
        )


def _scan(_: argparse.Namespace) -> int:
    workspace.prepare(Path.cwd())
    _warn_about_skipped_files()
    root = Path.cwd() / workspace.ASSETS
    result = assets.scan(root)
    assets.save_manifest(root, result.records)
    console.wrote(workspace.ASSETS / assets.MANIFEST_NAME)
    console.provide(entries=len(result.records))
    _report_changes(result)
    console.success(f"saved {len(result.records)} entries. Fill in the license and source fields by hand.")
    return 0


def register(commands: Commands) -> None:
    group = commands.add_parser("assets", help="shared assets in work/assets")
    actions = group.add_subparsers(dest="action", required=True)
    actions.add_parser("verify", help="check the manifest and SHA-256 sums").set_defaults(handler=_verify)
    actions.add_parser("scan", help="build the manifest from files in work/assets").set_defaults(handler=_scan)
    asset_report.register(actions)
