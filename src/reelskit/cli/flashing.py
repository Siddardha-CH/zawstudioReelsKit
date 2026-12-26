from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
from typing import TYPE_CHECKING

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.motion.render import packages_fix
from reelskit.standards import MAX_FLASHES_PER_S

if TYPE_CHECKING:
    from reelskit.delivery.flashing import Check, Flashing

NOTE = (
    "Note: this is help for the author of a film. It is not a medical test and not a certified analysis, "
    "and it cannot promise that a film is safe for everyone."
)


def _require_numpy() -> None:
    if importlib.util.find_spec("numpy") is None:
        raise RuntimeError(f"missing packages: numpy. Run: {packages_fix()}")


def _finished_film(path: Path) -> Path:
    """Return the film itself, or the full render of a project folder."""
    if not path.is_dir():
        return path
    film = path / "out" / f"{os.path.basename(os.path.abspath(path))}.mp4"
    if not film.is_file():
        raise FileNotFoundError(f"there is no {film}, render the project first or give the path of a film")
    return film


def _describe(film: Path, part: Flashing) -> str:
    end = part.span.start + part.span.duration
    more = " and on when the film starts again" if part.loops else ""
    kind = "flashes between red and another color" if part.red else "flashes"
    return (
        f"{film.name} from {part.span.start:.2f} to {end:.2f} s{more}: "
        f"{part.flashes:g} {kind} in one second, the limit is {MAX_FLASHES_PER_S}"
    )


def _moments(check: Check) -> list[dict[str, object]]:
    return [
        {
            "start_s": round(part.span.start, 3),
            "end_s": round(part.span.start + part.span.duration, 3),
            "flashes": part.flashes,
            "red": part.red,
            "loops": part.loops,
        }
        for part in check.parts
    ]


def _report(check: Check) -> int:
    summary = f"{check.film.name} passes: no large area flashes more than {MAX_FLASHES_PER_S} times in one second"
    return console.report([_describe(check.film, part) for part in check.parts], summary)


def _soften(check: Check, *, agreed: bool) -> int:
    """Offer a copy with weaker flashes, write it after a yes and check it again."""
    from reelskit.delivery import flashing

    out = flashing.softened_file(check.film)
    older = f" It replaces the older {out.name}." if out.exists() else ""
    question = f"Write a copy with weaker flashes to {out}? {check.film.name} stays as it is.{older}"
    if not agreed and not console.confirmed(question, "nothing was written"):
        console.show("Nothing was written. Answer y or add --yes to write the copy.")
        return 1
    console.show(f"Writing {out}. This can take as long as a render.")
    copy = flashing.measure(flashing.soften(check))
    console.wrote(out)
    console.provide(softened={"film": out, "moments": _moments(copy)})
    code = _report(copy)
    if code:
        console.show("The copy still flashes too much. Make the flashes smaller, slower or weaker in the film itself.")
    else:
        console.show(
            "Watch the whole copy before you publish it: the filter mixes frames, so fast parts can look gray."
        )
    return code


def _flashing(args: argparse.Namespace) -> int:
    if args.yes and not args.soften:
        raise ValueError("--yes works only with --soften")
    film = _finished_film(args.film)
    _require_numpy()
    from reelskit.delivery import flashing

    check = flashing.measure(film)
    code = _report(check)
    console.provide(film=film, limit_per_s=MAX_FLASHES_PER_S, moments=_moments(check))
    if check.parts:
        saved = flashing.save_frames(check)
        for frame in saved:
            console.wrote(frame)
        console.show(f"Frames of these moments ({len(saved)}): {saved[0].parent}")
        if args.soften:
            code = _soften(check, agreed=args.yes)
        else:
            advice = "or add --soften to get a copy with weaker flashes"
            console.show(f"Make the flashes smaller, slower or weaker, {advice}.")
    else:
        flashing.remove_frames(film)
    console.show(NOTE)
    return code


def register(commands: Commands) -> None:
    flashing = commands.add_parser("flashing", help="search a finished film for dangerous flashing (needs ffmpeg)")
    flashing.add_argument("film", type=Path, help="film file, or a project folder for its full render")
    flashing.add_argument("--soften", action="store_true", help="offer to write a copy with weaker flashes")
    flashing.add_argument("--yes", action="store_true", help="write the softened copy without a question")
    flashing.set_defaults(handler=_flashing)
