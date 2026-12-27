"""`reels cut <project> --remove-silence`: takes long pauses out of the cut list and leaves the clip to the next run."""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from reelskit.cli import console
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.footage import VIDEO_SUFFIXES
from reelskit.delivery.loop_preview import is_loop_preview
from reelskit.delivery.recording import Recording, file_comment, read_recording
from reelskit.project import cut_list
from reelskit.project.cut_list import Cut
from reelskit.sound import pauses
from reelskit.sound.pauses import Pauses
from reelskit.standards import MIN_PAUSE_S, PAUSE_MARGIN_S

HEADERS = ("recording", "quiet below", "quietest place", "cuts", "removed")


def _number(least: float, most: float, unit: str) -> Callable[[str], float]:
    """Return an argument type for a number with limits."""

    def read(text: str) -> float:
        try:
            value = float(text)
        except ValueError:
            value = float("nan")
        if not least <= value <= most:
            raise argparse.ArgumentTypeError(f"must be a number of {unit} from {least:g} to {most:g}, not '{text}'")
        return value

    return read


def add_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("long pauses of a person who speaks")
    action = "take them out of the cut list, or make a list from a recording; the next run without it makes the clip"
    group.add_argument("--remove-silence", action="store_true", help=action)
    again = "start the list again with this whole recording (default: the list, or the only video in video/)"
    group.add_argument("--file", type=Path, help=again)
    limit = "what is lower counts as quiet, for example -35 (default: follows the voice and the noise)"
    group.add_argument("--threshold", type=_number(-90, -1, "decibels"), metavar="DB", help=limit)
    shortest = f"shortest pause to take out (default: {MIN_PAUSE_S:g})"
    group.add_argument("--min-pause", type=_number(0.1, 60, "seconds"), metavar="SECONDS", help=shortest)
    margin = f"quiet time that stays before and after the words (default: {PAUSE_MARGIN_S:g})"
    group.add_argument("--margin", type=_number(0, 10, "seconds"), metavar="SECONDS", help=margin)


def require_fitting_options(args: argparse.Namespace) -> None:
    """Refuse an option that would do nothing, because the list and the clip are made by two runs."""
    own = {"--file": args.file, "--threshold": args.threshold, "--min-pause": args.min_pause, "--margin": args.margin}
    others = {"--out": args.out, "--zoom-cuts": args.zoom_cuts or None}
    chosen = [name for name, value in (others if args.remove_silence else own).items() if value is not None]
    if chosen and args.remove_silence:
        raise ValueError(f"--remove-silence only writes the cut list, use {' and '.join(chosen)} in the next run")
    if chosen:
        raise ValueError(f"{' and '.join(chosen)} can only be used with --remove-silence")


def _name_of(project: Path, file: Path) -> str:
    """Return the path of a recording as the list needs it. A person may also name it from the current folder."""
    found = next((path for path in (project / file, file) if path.is_file()), None)
    if found is None:
        raise FileNotFoundError(f"there is no recording {file} in {project} or in the folder where reels runs")
    place = Path(os.path.abspath(found))
    if place == Path(os.path.abspath(cut_list.clip_of(project))):
        raise ValueError(f"{file} is the clip that `reels cut` makes, name the recording")
    for folder in (os.path.abspath(project), os.path.abspath("")):
        if place.is_relative_to(folder):
            return place.relative_to(folder).as_posix()
    raise ValueError(f"the recording {file} must be in the project or in the folder where reels runs")


def _only_recording(project: Path) -> str:
    folder = project / "video"
    files = sorted(path for path in folder.glob("*") if path.suffix.lower() in VIDEO_SUFFIXES and path.is_file())
    found = [path.name for path in files if not is_loop_preview(path) and file_comment(path) != MARK]
    if not found:
        raise FileNotFoundError(f"there is no recording in {folder}, put one there or name it with --file")
    if len(found) > 1:
        raise ValueError(f"name a recording with --file, {folder} has {', '.join(found[:-1])} and {found[-1]}")
    return f"video/{found[0]}"


def choose_parts(project: Path, file: Path | None) -> tuple[Cut, ...]:
    """Return the parts to clean: the list of the project, or one part with a whole recording."""
    if file is None and cut_list.path_of(project).is_file():
        return cut_list.load(project)
    name = _name_of(project, file) if file else _only_recording(project)
    return (Cut(name, 0, read_recording(cut_list.recording_of(project, name) or project / name).duration),)


def _times(args: argparse.Namespace) -> tuple[float, float]:
    shortest = MIN_PAUSE_S if args.min_pause is None else args.min_pause
    margin = PAUSE_MARGIN_S if args.margin is None else args.margin
    if shortest <= 2 * margin and args.min_pause is None:
        raise ValueError(f"--margin {margin:g} is too long for pauses of {shortest:g} s: lower it or raise --min-pause")
    if shortest <= 2 * margin:
        raise ValueError(f"--min-pause must be more than two margins, so more than {2 * margin:g} s, not {shortest:g}")
    return shortest, margin


def _listen(recording: Recording, limit: float | None, shortest: float, margin: float) -> Pauses | None:
    """Find the pauses of a recording. One without any sound has nobody who speaks."""
    if not recording.channels:
        return None
    levels = pauses.measure(recording.file, recording.duration)
    found = pauses.find_limit(levels.peaks, shortest)
    return None if found is None else pauses.find(levels, found if limit is None else limit, shortest, margin)


def _seconds(cuts: Sequence[Cut], *names: str) -> float:
    return sum((cut.to - cut.from_) / cut.speed for cut in cuts if cut.file in names)


def _count(cuts: Sequence[Cut], name: str, found: Pauses) -> int:
    """Count the pauses that the list shows. A pause that an earlier run took out does not count again."""
    parts = [cut for cut in cuts if cut.file == name]
    return sum(any(cut.from_ < end and start < cut.to for cut in parts) for start, end in found.spans)


def _show(old: Sequence[Cut], new: Sequence[Cut], found: Mapping[str, Pauses]) -> str:
    """Print what happens to every recording and return the sum of it."""
    rows, values = [], []
    counts = {name: _count(old, name, pauses) for name, pauses in found.items()}
    for name, quiet in found.items():
        removed = _seconds(old, name) - _seconds(new, name)
        rows.append((name, f"{quiet.limit:g} dB", f"{quiet.quietest:.1f} dB", str(counts[name]), f"{removed:.1f} s"))
        levels = {"limit_db": quiet.limit, "quietest_db": round(quiet.quietest, 1)}
        values.append({"file": name, "cuts": counts[name], "removed": round(removed, 3)} | levels)
    before, after = (_seconds(cuts, *{cut.file for cut in cuts}) for cuts in (old, new))
    total = {"before": round(before, 3), "after": round(after, 3), "cuts": sum(counts.values())}
    parts = [cut.to_dict() for cut in new]
    console.show(console.table(HEADERS, rows), cuts=parts, silence=total | {"recordings": values})
    return f"{before:.1f} s -> {after:.1f} s, {total['cuts']} cut{'' if total['cuts'] == 1 else 's'}"


def write_list(
    project: Path, cuts: Sequence[Cut], recordings: Mapping[str, Recording], args: argparse.Namespace
) -> int:
    shortest, margin = _times(args)
    found: dict[str, Pauses] = {}
    for name, recording in recordings.items():
        if quiet := _listen(recording, args.threshold, shortest, margin):
            found[name] = quiet
        else:
            console.warning(f"{name} has no sound, so its parts stay as they are")
    kept = cut_list.take_out(cuts, {name: quiet.spans for name, quiet in found.items()}, margin)
    if not kept:
        raise ValueError("every part of the list is quiet, so nothing would stay. Choose a lower --threshold")
    summary = _show(cuts, kept, found)
    if kept == list(cuts):
        advice = "If you hear one, raise the limit with --threshold"
        console.success(f"no pause of {shortest:g} s or more to take out, so no list was written. {advice}")
        return 0
    if backup := cut_list.save(project, kept):
        console.success(f"copy of the old cut list saved: {backup}")
    console.success(f"{summary} saved: {cut_list.path_of(project)}")
    console.show("Read the list and change what you like. `reels cut` without --remove-silence makes the clip.")
    return 0
