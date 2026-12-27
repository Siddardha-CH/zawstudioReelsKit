from __future__ import annotations

import argparse
import shutil
from collections.abc import Sequence
from pathlib import Path

from reelskit.cli import console, pauses
from reelskit.cli.arguments import Commands
from reelskit.delivery.cut_clip import MARK, CutClip, has_one_shape, plan, save
from reelskit.delivery.cut_freshness import list_mark
from reelskit.delivery.cut_sources import PROGRAMS, read_recordings
from reelskit.delivery.file_type import require_type
from reelskit.delivery.profiles import QUALITIES
from reelskit.delivery.recording import Recording, file_comment
from reelskit.delivery.settings import own_ratio, read_json
from reelskit.project import captions, cut_captions, cut_list
from reelskit.project.backup import write_file
from reelskit.project.cut_captions import Moved, Span
from reelskit.schema import SpecError
from reelskit.standards import CUT_ZOOM

HEADERS = ("part", "recording", "from", "to", "speed", "in the clip", "note")
SHOWN_CAPTIONS = 10


def _require_programs() -> None:
    if missing := [name for name in PROGRAMS if shutil.which(name) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH, `reels cut` needs it")


def _recordings(project: Path, cuts: Sequence[cut_list.Cut]) -> dict[str, Recording]:
    _require_programs()
    recordings, problems = read_recordings(project, cuts)
    if problems:
        raise SpecError(problems)
    return recordings


def _require_own_clip(out: Path, recordings: dict[str, Recording]) -> None:
    """Refuse to replace a recording or any other video that this command did not make."""
    if out.exists() and any(out.samefile(recording.file) for recording in recordings.values()):
        advice = "Choose another --out, or another recording in the list"
        raise ValueError(f"{cut_list.FILE_NAME} names {out}, the file that this command saves. {advice}")
    if out.exists() and file_comment(out) != MARK:
        raise FileExistsError(f"{out} is not a clip from `reels cut`, so it stays as it is. Choose another --out")


def _spans(cuts: Sequence[cut_list.Cut], clip: CutClip) -> list[Span]:
    pairs = zip(cuts, clip.pieces, strict=True)
    return [
        Span(cut.file, cut.from_, cut.speed, clip.second(piece.frames.start), clip.second(piece.frames.stop))
        for cut, piece in pairs
    ]


def _show(cuts: Sequence[cut_list.Cut], spans: Sequence[Span]) -> None:
    rows, values = [], []
    for number, (cut, span) in enumerate(zip(cuts, spans, strict=True), start=1):
        from_, to, first, last = map(captions.clock, (cut.from_, cut.to, span.first, span.last))
        rows.append((str(number), cut.file, from_, to, f"{cut.speed:g}", f"{first} to {last}", cut.note))
        place = {"clip_from": round(span.first, 3), "clip_to": round(span.last, 3)}
        values.append({"speed": cut.speed, "note": cut.note} | cut.to_dict() | place)
    console.show(console.table(HEADERS, rows), cuts=values)


def _captions_of(video: Path) -> Path:
    return video.with_name(f"{video.stem}{cut_captions.ENDINGS[0]}")


def _warn_about_text(file: Path, numbers: Sequence[int]) -> None:
    shown = ", ".join(map(str, numbers[:SHOWN_CAPTIONS]))
    more = f" and {len(numbers) - SHOWN_CAPTIONS} more" if len(numbers) > SHOWN_CAPTIONS else ""
    console.warning(
        f"{file.name} has no word times. These captions lost a part of their time and keep their whole text, "
        f"compare them with the clip: {shown}{more}"
    )


def _save_captions(target: Path, moved: Moved, files: dict[str, Path]) -> None:
    for name, numbers in moved.unsure.items():
        _warn_about_text(files[name], numbers)
    if backup := write_file(target, cut_captions.to_text(moved.captions).encode()):
        console.success(f"copy of the old captions saved: {backup}")
    console.provide(captions={"file": target, "count": len(moved.captions)})
    count = "1 caption" if len(moved.captions) == 1 else f"{len(moved.captions)} captions"
    console.success(f"{count} moved to the times of the clip: {target}")


def _warn_about_captions(target: Path, recording: Path) -> None:
    """Say why the captions of the project stay as they are when no recording has captions of its own."""
    if target.is_file():
        console.warning(
            f"{target} was not changed, because no recording has captions of its own. If its times belong to a "
            f"recording, copy it to {_captions_of(recording)} and cut again"
        )


def _remove_silence(project: Path, args: argparse.Namespace) -> int:
    _require_programs()
    cuts = pauses.choose_parts(project, args.file)
    return pauses.write_list(project, cuts, _recordings(project, cuts), args)


def _cut(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    if not (project / "data").is_dir():
        raise FileNotFoundError(f"no such project: {project}")
    pauses.require_fitting_options(args)
    if args.remove_silence:
        return _remove_silence(project, args)
    out: Path = args.out or cut_list.clip_of(project)
    require_type(out, ".mp4")
    cuts = cut_list.load(project)
    recordings = _recordings(project, cuts)
    _require_own_clip(out, recordings)
    files = {name: file for name, found in recordings.items() if (file := cut_captions.file_of(found.file))}
    texts = {name: cut_captions.load(file) for name, file in files.items()}
    parts = [(recordings[cut.file], cut.from_, cut.to, cut.speed) for cut in cuts]
    layout = own_ratio(read_json(project / "data" / "reel.json")).layout
    clip = plan(parts, CUT_ZOOM if args.zoom_cuts else 1, layout)
    spans = _spans(cuts, clip)
    _show(cuts, spans)
    _render(clip, out, args.quality, list_mark(cuts, args.zoom_cuts))
    if args.zoom_cuts:
        console.show("Add --zoom-cuts to every `reels cut` of this project, because a cut without it has no zoom.")
    target = _captions_of(out) if args.out else project / "data" / captions.FILE_NAME
    if texts:
        _save_captions(target, cut_captions.move(spans, texts), files)
    elif not args.out:
        _warn_about_captions(target, recordings[cuts[0].file].file)
    return 0


def _render(clip: CutClip, out: Path, quality: str, made_from: str) -> None:
    width, height = clip.size
    if not has_one_shape(clip):
        console.warning(f"the recordings have different shapes, so each one fills {width}x{height} and loses its edges")
    with console.progress():
        save(clip, QUALITIES[quality], out, made_from)
    size = {"width": width, "height": height, "fps": round(float(clip.rate), 3), "sound": clip.has_sound}
    console.provide(clip={"file": out, "seconds": round(clip.seconds, 3)} | size)
    parts = "1 part" if len(clip.pieces) == 1 else f"{len(clip.pieces)} parts"
    console.success(f"clip of {clip.seconds:.1f} s from {parts} saved: {out}")


def register(commands: Commands) -> None:
    cut = commands.add_parser("cut", help="join the parts of recordings in data/cuts.json to one clip")
    cut.add_argument("project_dir", type=Path, help="project folder with the cut list data/cuts.json")
    cut.add_argument("--out", type=Path, help="MP4 file for the clip (default: video/cut-01.mp4 in the project)")
    cut.add_argument("--quality", choices=tuple(QUALITIES), default="standard", help="encoder effort")
    zoom = f"enlarge every second part {CUT_ZOOM:g} times where a recording jumps, which hides the jump"
    cut.add_argument("--zoom-cuts", action="store_true", help=zoom)
    pauses.add_options(cut)
    cut.set_defaults(handler=_cut)
