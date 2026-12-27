from __future__ import annotations

import argparse
from dataclasses import replace
from itertools import count
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands, positive
from reelskit.cli.checks import require_engine_file
from reelskit.delivery.settings import Choice, resolve
from reelskit.film import cuts
from reelskit.film.spec import FilmSpec, load_spec
from reelskit.project import beats
from reelskit.shell import quoted
from reelskit.standards import SNAP_LIMIT_S


def _text_film(project_dir: Path) -> FilmSpec:
    """Return the film with the frame rate of its render. Only a text film has its scenes in a JSON file."""
    path = require_engine_file(project_dir)
    spec = load_spec(path) if path.name == "film.json" else None
    if spec is None or spec.composition:
        advice = f"read data/{beats.FILE_NAME} there instead"
        raise ValueError(f"the scenes of this film are in its page, not in film.json: {advice}")
    return replace(spec, fps=resolve(project_dir, Choice()).fps)


def _saved_beats(project_dir: Path) -> tuple[float, ...]:
    content, music = beats.load(project_dir), beats.film_music(project_dir)
    if music is None:
        return content.beats
    advice = f"run `reels beats {quoted(project_dir)}` to use the music of the film"
    if content.file != music.file:
        console.warning(f"{beats.FILE_NAME} is made from {content.file}, but the film plays {music.file}: {advice}")
    elif content.start_s not in (None, music.start_s):
        moved = f"counts {music.file} from {content.start_s:g} s, but the film plays it from {music.start_s:g} s"
        console.warning(f"{beats.FILE_NAME} {moved}: {advice}")
    elif content.at != music.at:
        moved = f"counts {music.file} from second {content.at:g} of the film, but it starts at {music.at:g} s"
        console.warning(f"{beats.FILE_NAME} {moved}: {advice}")
    return content.beats


def show_distances(project_dir: Path) -> None:
    """Print how far every scene change is from the nearest beat."""
    spec, times = _text_film(project_dir), _saved_beats(project_dir)
    rows: list[tuple[str, str, str]] = []
    values = []
    near = 0
    for change in cuts.changes(spec):
        late = cuts.late(change.frame, times, spec.fps)
        side = " late" if late > 0 else " early"
        near += round(abs(late) * spec.fps, 6) <= 1
        distance = f"{abs(late) * 1000:.0f} ms ({abs(late) * spec.fps:.1f} frames){side if round(late, 3) else ''}"
        rows.append((f"{change.frame / spec.fps:.3f}", str(change), distance))
        values.append({"second": round(change.frame / spec.fps, 3), "change": str(change), "late_s": round(late, 3)})
    console.show(console.table(("second", "change", "distance from the nearest beat"), rows), beat_distances=values)
    console.show(f"{near} of {len(rows)} scene changes are within one frame of a beat at {spec.fps} fps")


def _result(move: cuts.Move, fps: int) -> str:
    if move.obstacle:
        return f"stays, {move.obstacle}"
    frames = move.frame - move.change.frame
    return f"moves {frames * 1000 / fps:+.0f} ms ({frames:+d} frames)" if frames else "is on a beat"


def _values(move: cuts.Move, fps: int) -> dict[str, object]:
    return {
        "second": round(move.change.frame / fps, 3),
        "new_second": round(move.frame / fps, 3),
        "change": str(move.change),
        "frames": move.frame - move.change.frame,
        "obstacle": move.obstacle or None,
    }


def _write(path: Path, moves: list[cuts.Move], fps: int) -> Path:
    """Save the new times next to a copy of the old file and return the copy. An older copy is never replaced."""
    old = path.read_bytes()
    copy = next(name for number in count(1) if not (name := path.with_name(f"{path.name}.bak{number}")).exists())
    copy.write_bytes(old)
    path.write_bytes(cuts.rewrite(old.decode("utf-8"), moves, fps).encode("utf-8"))
    return copy


def _snap(project_dir: Path, spec: FilmSpec, limit: float, confirmed: bool) -> int:
    moves, fps = cuts.plan(spec, _saved_beats(project_dir), limit), spec.fps
    rows = [
        (f"{move.change.frame / fps:.3f}", f"{move.frame / fps:.3f}", str(move.change), _result(move, fps))
        for move in moves
    ]
    table = console.table(("second", "new second", "change", "plan"), rows)
    console.show(table, plan=[_values(move, fps) for move in moves])
    path = project_dir / "data" / "film.json"
    if all(move.frame == move.change.frame for move in moves):
        console.show(f"Nothing to move, {path} stays as it is")
    elif confirmed:
        copy = _write(path, moves, fps)
        console.wrote(copy)
        console.success(f"new times saved in {path}, the old file is {copy.name}")
    else:
        console.show(f"This is only a plan. Add --yes to write it to {path}")
    return 0


def _find(args: argparse.Namespace) -> None:
    per_bar = args.beats_per_bar or beats.BEATS_PER_BAR
    found = beats.find(args.project_dir, args.file, args.first_bar, per_bar)
    content, played = found.content, found.music
    end = played.start_s + found.seconds
    music = {"file": content.file, "from_s": played.start_s, "to_s": end, "at_s": played.at}
    start = f", starts at {played.at:g} s of the film" if played.at else ""
    console.show(f"music: {content.file}, from {played.start_s:g} to {end:g} s{start}", music=music)
    tempo = f"tempo: {content.bpm:.1f} BPM, confidence {found.confidence:.2f} on a scale from 0 to 1"
    console.show(tempo, tempo_bpm=content.bpm, confidence=found.confidence)
    console.provide(beats=content.beats, bars=content.bars)
    if found.silence_s:
        console.warning(f"the music is {found.silence_s:.1f} s shorter than the film and does not repeat")
    if args.first_bar is None:
        console.show(f"bars: a guess with {per_bar} beats in each, --first-bar <second> corrects it")
    beats.save(args.project_dir, content)
    target = beats.path_of(args.project_dir)
    console.success(f"{len(content.beats)} beats and {len(content.bars)} first beats of bars saved in {target}")


def _beats(args: argparse.Namespace) -> int:
    if not (args.project_dir / "data").is_dir():
        raise FileNotFoundError(f"no such project: {args.project_dir}")
    if not args.snap and (args.yes or args.limit is not None):
        raise ValueError("--limit and --yes work only together with --snap")
    limit = SNAP_LIMIT_S if args.limit is None else args.limit
    if not limit > 0:
        raise ValueError(f"--limit must be above 0 seconds, not {limit:g}")
    spec = _text_film(args.project_dir) if args.snap else None
    asked = any(value is not None for value in (args.file, args.first_bar, args.beats_per_bar))
    if spec is None or asked or not beats.path_of(args.project_dir).is_file():
        _find(args)
    return _snap(args.project_dir, spec, limit, args.yes) if spec else 0


def register(commands: Commands) -> None:
    command = commands.add_parser("beats", help="find the beats of the music and move scene changes to them")
    command.add_argument("project_dir", type=Path)
    command.add_argument("file", type=Path, nargs="?", help="sound or film file (default: the music of the film)")
    command.add_argument("--first-bar", type=float, metavar="SECOND", help="second of the film where a bar starts")
    command.add_argument("--beats-per-bar", type=positive, metavar="COUNT", help="default: 4")
    command.add_argument("--snap", action="store_true", help="show how the scene changes of film.json move to beats")
    limit = f"longest move of a scene change with --snap (default: {SNAP_LIMIT_S:g})"
    command.add_argument("--limit", type=float, metavar="SECONDS", help=limit)
    command.add_argument("--yes", action="store_true", help="write the plan of --snap to film.json")
    command.set_defaults(handler=_beats)
