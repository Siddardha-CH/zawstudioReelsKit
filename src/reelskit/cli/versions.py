from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from reelskit import __version__
from reelskit.cli import console, params
from reelskit.cli.arguments import Commands, positive
from reelskit.delivery.output import replacing
from reelskit.delivery.settings import Settings
from reelskit.film import spec as film_spec
from reelskit.project import versions
from reelskit.project.results import claim_results, results_folder
from reelskit.project.sources import Sources, differences, not_compared, snapshot
from reelskit.project.versions import Description, RenderSettings, SavedVersion
from reelskit.sound.target import LoudnessTarget

type Engine = Callable[[argparse.Namespace, Path, Path, Settings], LoudnessTarget | None]

SHOWN_DIFFERENCES = 5
RENDER_OPTIONS = ("provider", "fps", "size", "ratio", "quality", "workers", "platform")


def _wanted(args: argparse.Namespace, settings: Settings) -> bool:
    """Tell whether this render makes a version. The project setting keeps only whole films in final quality.

    ``keep`` is None without ``--keep``, and False for a command that never makes versions.
    """
    if args.keep is False:
        return False
    preview = args.start is not None or args.end is not None
    if args.keep:
        if preview:
            raise ValueError("--keep saves only the whole film, remove --from and --to")
        return True
    if preview or not versions.keeps_versions(args.project_dir):
        return False
    if settings.quality.name == "draft":
        console.show("Note: a draft is not saved as a version, add --keep to save it.")
        return False
    return True


def _render_settings(args: argparse.Namespace, path: Path, settings: Settings) -> RenderSettings:
    animated = path.name == "motion.json"
    engine = "motion" if animated else args.provider or film_spec.load_spec(path, settings.ratio).provider
    given = {name: getattr(args, name, None) for name in RENDER_OPTIONS}
    options = tuple(f"--{name} {value}" for name, value in given.items() if value is not None)
    options += params.options(args.chosen)
    size = settings.size
    return RenderSettings(engine, settings.fps, size.name, size.width, size.height, settings.quality.name, options)


def _shortened(items: Sequence[str]) -> str:
    more = [f"{len(items) - SHOWN_DIFFERENCES} more"] if len(items) > SHOWN_DIFFERENCES else []
    return ", ".join([*items[:SHOWN_DIFFERENCES], *more])


def _snapshot(project: Path) -> Sources:
    """Take the state of the project and name the files that cannot be read. They never stop a render or the list."""
    sources = snapshot(project, Path.cwd())
    if sources.unread:
        console.warning(
            f"cannot read {_shortened(sorted(sources.unread))}, so a change there will not be noticed. "
            "Close the program that uses it, or connect its disk"
        )
    return sources


def run_engine(
    engine: Engine, name: str, args: argparse.Namespace, path: Path, out: Path, settings: Settings
) -> LoudnessTarget | None:
    """Render the film, and save it as a version when the user or the project asks for it.

    A version is rendered to its numbered file. The finished film then gets its usual name as well, so two renders at
    the same time cannot mix up their films. After the render nothing deletes the film, also when the user stops the
    measurement.
    """
    if args.out is not None:
        versions.refuse_kept_film(args.out)
    if not _wanted(args, settings):
        return engine(args, path, out, settings)
    sources = _snapshot(args.project_dir)
    choices = _render_settings(args, path, settings)
    with replacing(out) as usual:
        with versions.next_version(claim_results(args.project_dir), name) as (number, film):
            target = engine(args, path, film, settings)
        now = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
        facts = versions.measure(film, with_loudness=target is not None)
        versions.save(film, Description(number, now, __version__, choices, facts, sources))
        versions.link_or_copy(film, usual)
    console.success(f"saved as version {number}, the same film is in {out}")
    return target


def _date(version: SavedVersion) -> str:
    return datetime.fromisoformat(version.details.rendered_at).astimezone().strftime("%Y-%m-%d %H:%M")


def _length(version: SavedVersion) -> str:
    seconds = version.details.film.length_s
    return "unknown" if seconds is None else f"{seconds:.1f} s"


def _megabytes(version: SavedVersion) -> str:
    return f"{version.details.film.bytes / 1e6:.1f} MB"


def _compared(before: Sources, now: Sources) -> tuple[str, list[str]]:
    """Return one word about all sources of a version and what is known about each file."""
    changes = differences(before, now)
    unclear = [f"cannot compare {path}" for path in not_compared(before, now)]
    state = "changed since" if changes else "not certain" if unclear else "same as now"
    return state, changes + unclear


def _values(version: SavedVersion, state: str, found: Sequence[str]) -> dict[str, object]:
    """Return what ``--json`` tells about a version."""
    return {
        "number": version.number,
        "film": version.film,
        "rendered_at": version.details.rendered_at,
        "kit_version": version.details.kit_version,
        "note": version.details.note,
        "settings": version.details.settings,
        "measured": version.details.film,
        "commit": version.details.sources.commit,
        "uncommitted_changes": version.details.sources.uncommitted_changes,
        "sources": state,
        "differences": found,
    }


def _list(project: Path, saved: Sequence[SavedVersion]) -> None:
    """Print a table and, below it, which files differ from the ones that a version was made from."""
    now = _snapshot(project)
    compared = [_compared(version.details.sources, now) for version in saved]
    rows = [
        (
            str(version.number),
            _date(version),
            _length(version),
            _megabytes(version),
            state,
            version.details.note,
        )
        for version, (state, _) in zip(saved, compared, strict=True)
    ]
    lines = [console.table(("Version", "Date", "Length", "Size", "Sources", "Note"), rows)]
    values = []
    for version, (state, found) in zip(saved, compared, strict=True):
        values.append(_values(version, state, found))
        if found:
            lines.append(f"Since version {version.number}: {_shortened(found)}")
    console.show("\n".join(lines), versions=values)


def _show(project: Path, version: SavedVersion) -> None:
    settings, film, sources = version.details.settings, version.details.film, version.details.sources
    size = f"{settings.size} ({settings.width} x {settings.height})"
    unsaved = " and changes that were not committed" if sources.uncommitted_changes else ""
    rows = [
        ("Film", f"{version.film.name}, {_length(version)}, {_megabytes(version)}"),
        ("Rendered", f"{_date(version)}, reelskit {version.details.kit_version}, {settings.engine} engine"),
        ("Settings", f"{settings.fps} fps, {size}, {settings.quality} quality"),
        ("Options", " ".join(settings.options) or "none"),
        ("Loudness", "not measured" if film.loudness_lufs is None else f"{film.loudness_lufs:.1f} LUFS"),
        ("Commit", f"{sources.commit}{unsaved}" if sources.commit else "none, git does not track this project"),
        ("Note", version.details.note or "none"),
    ]
    state, found = _compared(sources, _snapshot(project))
    rows += [("Since then", change) for change in found or ["no file changed"]]
    console.show(console.table((f"Version {version.number}", ""), rows), version=_values(version, state, found))


def _film_problem(version: SavedVersion) -> str | None:
    if version.is_missing:
        return f"is missing, --remove {version.number} deletes its description"
    try:
        return "is not the saved film any more, another program changed it" if version.is_changed else None
    except OSError:
        return "cannot be read, so nobody knows whether it is still the saved film. Close the program that uses it"


def _warn_about_films(saved: Sequence[SavedVersion]) -> None:
    for version in saved:
        if problem := _film_problem(version):
            console.warning(f"{version.film.name} {problem}")


def _remove(chosen: Sequence[SavedVersion], yes: bool) -> int:
    """Remove versions after a question. A film that is not the saved one any more stays."""
    changed = [version for version in chosen if version.is_changed]
    for version in changed:
        console.warning(f"{version.film.name} stays, because another program changed it. Delete it yourself")
    removable = [version for version in chosen if version not in changed]
    if not removable:
        console.show("There is nothing to remove.")
        return 1 if changed else 0
    rows = [_removal_row(version) for version in removable]
    table = console.table(("Film", "Date", "Size", "Note"), rows)
    console.show(
        f"These versions will be removed for good:\n{table}", to_remove=[version.film for version in removable]
    )
    if not yes and not console.confirmed(f"Remove {len(removable)} of the saved versions?", "nothing was removed"):
        console.show("Nothing was removed.")
        return 0
    for version in removable:
        versions.remove(version)
        console.success(f"removed version {version.number}")
    return 1 if changed else 0


def _removal_row(version: SavedVersion) -> tuple[str, str, str, str]:
    return version.film.name, _date(version), _megabytes(version), version.details.note


def _refuse_options_without_effect(args: argparse.Namespace) -> None:
    removing = args.remove is not None or args.keep_last is not None
    if args.yes and not removing:
        raise ValueError("--yes works only with --remove or --keep-last")
    if args.version is not None and removing:
        raise ValueError("--version works alone or with --note, --remove takes the number itself")


def _versions(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    _refuse_options_without_effect(args)
    if not project.is_dir():
        raise FileNotFoundError(f"the project folder does not exist: {project}")
    saved, problems = versions.load(results_folder(project))
    for problem in problems:
        console.warning(f"a version is left out: {problem}")
    if args.remove is not None:
        return _remove([versions.find(saved, args.remove)], args.yes)
    if args.keep_last is not None:
        return _remove(saved[: -args.keep_last], args.yes)
    _warn_about_films(saved)
    if args.note is not None:
        version = versions.find(saved, args.version)
        versions.add_note(version, args.note)
        console.success(f"saved the note with version {version.number}")
    elif args.version is not None:
        _show(project, versions.find(saved, args.version))
    elif saved:
        _list(project, saved)
    else:
        console.show(f"There are no saved versions yet: {versions.HOW_TO_KEEP}.")
        console.provide(versions=[])
    return 0


def register(commands: Commands) -> None:
    parser = commands.add_parser("versions", help="list the saved versions of a film, add notes and remove old ones")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--version", type=positive, metavar="NUMBER", help="show everything about this version")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--note", help="save a note with the newest version or with the one set in --version")
    action.add_argument("--remove", type=positive, metavar="NUMBER", help="remove this version after a question")
    action.add_argument(
        "--keep-last", type=positive, metavar="COUNT", help="remove all but the newest, after a question"
    )
    parser.add_argument("--yes", action="store_true", help="remove without a question")
    parser.set_defaults(handler=_versions)
