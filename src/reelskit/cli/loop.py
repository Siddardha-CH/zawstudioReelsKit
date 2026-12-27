from __future__ import annotations

import argparse
import os
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.delivery.file_type import require_type
from reelskit.delivery.loop import Loop, check, save_preview
from reelskit.delivery.loop_preview import loop_preview_file
from reelskit.delivery.settings import read_json


def _find_film(path: Path) -> Path:
    """Accept a film, or a project folder with a rendered film."""
    if not path.is_dir():
        return path
    film = path / "out" / f"{os.path.basename(os.path.abspath(path))}.mp4"
    if not film.is_file():
        raise FileNotFoundError(f"there is no {film}, run `reels render {path}` first or name another film")
    return film


def _checked(film: Path) -> Loop:
    loop = check(film)
    console.provide(loop={"film": film, "smooth": loop.smooth, "picture": loop.picture, "sound": loop.sound})
    show = console.success if loop.smooth else console.warning
    show(f"loop of {film.name}, {loop}")
    return loop


def _save(loop: Loop, preview: Path) -> None:
    console.success(f"saved the end and the start of the film as a preview: {save_preview(loop, preview)}")


def check_after_render(project: Path, film: Path, usual: Path) -> None:
    """Check a new film when its project asks for it. The film is ready, so a failed check gives only a warning.

    The preview gets its name from the ``usual`` film, because an export folder holds only files for the platform.
    """
    if not read_json(project / "data" / "reel.json").get("loop", False):
        return
    stopped = "the loop check stopped"
    try:
        loop = _checked(film)
        stopped = "the loop check saved no preview"
        _save(loop, loop_preview_file(usual))
    except (OSError, RuntimeError, ValueError) as error:
        console.warning(f"{stopped}: {error}")


def _loop(args: argparse.Namespace) -> int:
    film = _find_film(args.film)
    preview: Path = args.out or loop_preview_file(film)
    require_type(preview, ".mp4")
    _save(_checked(film), preview)
    return 0


def register(commands: Commands) -> None:
    loop = commands.add_parser("loop", help="check if a film loops smoothly and save a preview of the join")
    loop.add_argument("film", type=Path, help="video file, or a project folder with a rendered film")
    loop.add_argument("--out", type=Path, help="MP4 file for the preview (default: <film>.loop.mp4 next to the film)")
    loop.set_defaults(handler=_loop)
