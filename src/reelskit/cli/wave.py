from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import checks, console
from reelskit.cli.arguments import Commands
from reelskit.delivery.file_type import require_type
from reelskit.delivery.settings import Choice, resolve
from reelskit.film import spec as film
from reelskit.motion import spec as motion
from reelskit.project.loudness_target import loudness_target, with_target
from reelskit.project.marks import find_marks
from reelskit.project.results import claim_results
from reelskit.project.sound_picture import save_picture
from reelskit.project.timeline import read_timeline


def _wave(args: argparse.Namespace) -> int:
    """Save the picture and print its marks. They are notes for a person, so they do not change the exit code."""
    project: Path = args.project_dir
    path = checks.require_engine_file(project)
    out: Path = args.out or claim_results(project) / "wave.png"
    require_type(out, ".png")
    spec = motion.load_spec(path) if path.name == "motion.json" else film.load_spec(path)
    checks.require_renderable(spec)
    spec = with_target(spec, loudness_target(project))
    fps = resolve(project, Choice(size="1080p")).fps
    timeline = read_timeline(project, path, spec)
    console.show(f"Sound: {timeline.sound_source}", sound_source=timeline.sound_source)
    if timeline.changes is None:
        advice = "render the film with `reels render` to compare the hits with them"
        console.warning(f"scene changes are {timeline.change_source}: {advice}")
        console.provide(scene_changes=None)
    else:
        found = f"Scene changes: {len(timeline.changes)}, {timeline.change_source}"
        console.show(found, scene_changes=timeline.changes)
    marks = find_marks(timeline.levels, timeline.hits, timeline.changes or (), fps)
    for number, mark in enumerate(marks, start=1):
        console.warning(f"{number}. {mark}")
    save_picture(timeline, marks, out)
    console.provide(change_source=timeline.change_source, places=marks)
    count = "1 place" if len(marks) == 1 else f"{len(marks)} places"
    console.success(f"saved the picture of the sound, {count} to check: {out}")
    return 0


def register(commands: Commands) -> None:
    wave = commands.add_parser("wave", help="save a picture of the sound with scene changes, captions and beats")
    wave.add_argument("project_dir", type=Path)
    wave.add_argument("--out", type=Path, help="PNG file (default: out/wave.png)")
    wave.set_defaults(handler=_wave)
