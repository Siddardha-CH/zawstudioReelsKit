from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.cli.checks import require_engine_file
from reelskit.delivery import cut_freshness
from reelskit.delivery.file_type import require_type
from reelskit.project.credits import full_text, post_text, review
from reelskit.project.used_assets import used_assets


def _find_files(film: Path, root: Path) -> list[Path]:
    """Warn about names without a file. Without any file, the wrong folder would look like a film without credits."""
    used = used_assets(film, root)
    for source, name in used.unresolved:
        console.warning(
            f"{source.as_posix()}: cannot find '{name}'. If the film uses such a file, add its credit by hand"
        )
    if used.unresolved and not used.files:
        raise FileNotFoundError(
            "no file that this film names was found. Run the command in the folder where these paths start, "
            "or write the credits by hand"
        )
    return used.files


def _save(text: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"{text}\n", encoding="utf-8")
    console.success(f"saved the credits: {out}")


def _credits(args: argparse.Namespace) -> int:
    root, out = Path.cwd(), args.out
    if out is not None:
        require_type(out, ".txt")
    files = _find_files(require_engine_file(args.project_dir), root)
    found = review(files, root, args.own)
    for note in (*cut_freshness.notes(args.project_dir), *found.warnings):
        console.warning(note)
    if found.problems:
        return console.report(found.problems, "")
    text = full_text(found.credits)
    console.show(text, credits=found.credits, post=post_text(found.credits))
    if out is not None:
        _save(text, out)
    console.success(f"media and font files in the film: {len(found.credits)}. This is help and not legal advice")
    return 0


def register(commands: Commands) -> None:
    command = commands.add_parser("credits", help="write the credits and licenses of the files that a film uses")
    command.add_argument("project_dir", type=Path)
    command.add_argument("--out", type=Path, help="also save the text to this .txt file")
    command.add_argument(
        "--own", action="store_true", help="you made all files that are not in work/assets and have no license"
    )
    command.set_defaults(handler=_credits)
