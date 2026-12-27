from __future__ import annotations

import argparse
import json
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.project.json_schema import FILES, build_schema, schema_name


def _save(files: list[str], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for file in files:
        path = folder / schema_name(file)
        text = json.dumps(build_schema(file), indent=2, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8", newline="\n")
        console.success(f"saved the schema of {file}: {path}")


def _schema(args: argparse.Namespace) -> int:
    if args.out is not None:
        _save([args.file] if args.file else list(FILES), args.out)
    elif args.file:
        schema = build_schema(args.file)
        console.show(json.dumps(schema, indent=2, ensure_ascii=False), schema=schema)
    else:
        rows = [(file, schema_name(file)) for file in FILES]
        listed = [{"file": file, "schema_file": name} for file, name in rows]
        table = console.table(("File", "Schema"), rows)
        console.show(f"{table}\nTo save them for your editor: `reels schema --out schemas`", schemas=listed)
    return 0


def register(commands: Commands) -> None:
    schema = commands.add_parser("schema", help="print the JSON Schema of a data file, for help in your editor")
    schema.add_argument("file", nargs="?", choices=FILES, help="without it the command lists all files")
    schema.add_argument("--out", type=Path, metavar="FOLDER", help="save the schema, or all of them, in this folder")
    schema.set_defaults(handler=_schema)
