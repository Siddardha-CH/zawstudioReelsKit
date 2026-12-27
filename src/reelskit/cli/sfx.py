from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands, positive
from reelskit.delivery.profiles import pick
from reelskit.delivery.settings import engine_file
from reelskit.project import sfx
from reelskit.sound.library import EFFECTS, SWELLING

PLAYERS = (("ffplay", "-v", "error", "-nodisp", "-autoexit"), ("afplay",), ("paplay",), ("aplay", "-q"))


def _list(_: argparse.Namespace) -> int:
    values = [{"name": name, "moment": moment} for name, moment in EFFECTS.items()]
    console.show(console.table(("effect", "fits"), list(EFFECTS.items())), effects=values)
    return 0


def _player() -> tuple[str, ...]:
    for command in PLAYERS:
        if shutil.which(command[0]):
            return command
    raise RuntimeError(
        "no program that plays sound was found: install ffmpeg with ffplay, "
        "or save the effect with `reels sfx add` and open the file"
    )


def _play(args: argparse.Namespace) -> int:
    pick(EFFECTS, args.name, "effect")
    player = _player()
    with tempfile.TemporaryDirectory(prefix="reels-sfx-") as folder:
        for seed in args.seed:
            command = [*player, str(sfx.write(args.name, seed, Path(folder)).file)]
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, check=False)
            if result.returncode != 0:
                raise RuntimeError(f"{player[0]} failed: {result.stderr.decode('utf-8', 'replace').strip()[-600:]}")
            console.success(f"played {args.name}, seed {seed}")
    return 0


def _film_line(effect: sfx.SavedEffect, project: Path) -> str:
    """Show how the film plays the effect. Only a text film reads sound files, an animated one has its score."""
    film = engine_file(project)
    if film is not None and film.name == "motion.json":
        code = f'bus.add(effect("{effect.name}", {effect.seed}), at=1.5)'
        return (
            f"An animated film plays effects from its score.py: from reelskit.sound.recipes import effect, then {code}"
        )
    root, file = Path.cwd().resolve(), effect.file.resolve()
    name = (file.relative_to(root) if file.is_relative_to(root) else file).as_posix()
    track = {"file": name, "role": "effect", "scene": "name of the scene", "at": _start(effect)}
    return f'In film.json: "tracks": [{json.dumps(track, ensure_ascii=False)}]'


def _start(effect: sfx.SavedEffect) -> float:
    return -round(effect.loudest_s, 2) if effect.name in SWELLING else 0


def _add(args: argparse.Namespace) -> int:
    pick(EFFECTS, args.name, "effect")
    if not (args.project_dir / "data").is_dir():
        raise FileNotFoundError(f"no such project: {args.project_dir}")
    saved = [sfx.add(args.name, seed, args.project_dir) for seed in args.seed]
    for effect in saved:
        console.success(f"saved {effect.name}, seed {effect.seed}, {effect.length_s:.2f} s: {effect.file}")
    console.wrote(args.project_dir / sfx.MANIFEST)
    console.provide(effects=saved)
    for effect in saved if args.name in SWELLING else ():
        lead = f"{effect.loudest_s:.2f} s"
        console.show(f"{effect.file.stem} is loudest {lead} after its start, so start it {lead} before its moment")
    console.show(_film_line(saved[0], args.project_dir))
    return 0


def register(commands: Commands) -> None:
    group = commands.add_parser("sfx", help="built-in sound effects: list them, play them and add them to a project")
    actions = group.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="show every effect and the moment that it fits").set_defaults(handler=_list)
    play = actions.add_parser("play", help="play an effect on this computer")
    add = actions.add_parser("add", help="save an effect as WAV with its license in assets/sfx/kit of a project")
    for action, handler in ((play, _play), (add, _add)):
        action.add_argument("name", help="name from `reels sfx list`")
        action.set_defaults(handler=handler)
    add.add_argument("project_dir", type=Path)
    for action in (play, add):
        action.add_argument(
            "--seed",
            type=positive,
            nargs="+",
            default=[1],
            help="variant of the effect, or several of them (default 1)",
        )
