"""``reels export``: a folder with everything that a person needs to publish the film, for every platform."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path

from reelskit import progress
from reelskit.cli import console, export_files, export_plan, export_results, json_data, params, render
from reelskit.cli.arguments import Commands
from reelskit.cli.export_plan import Picture, Target
from reelskit.cli.export_results import CHECKS, FILM, LOUDNESS, Result
from reelskit.cli.platform_label import concerns
from reelskit.delivery.output import replacing
from reelskit.delivery.platform_limits import film_conflicts, listed
from reelskit.delivery.profiles import PLATFORMS
from reelskit.delivery.resize import resize
from reelskit.delivery.runner import require_ffmpeg
from reelskit.project import versions
from reelskit.project.config import film_length
from reelskit.project.results import results_place
from reelskit.sound.target import LoudnessTarget
from reelskit.work_folder import work_folder

RENDERED, COPIED, ENCODED = "rendered", "copied", "encoded again"
WHOLE_FILM = {"start": None, "end": None, "skip_loudness": False, "skip_picture_check": False}


def _whole_film(args: argparse.Namespace) -> argparse.Namespace:
    """Return the arguments with which ``reels render`` would render and check the whole film."""
    platform = args.platform and ",".join(args.platform)
    return argparse.Namespace(**vars(args) | WHOLE_FILM | {"platform": platform, "out": None})


class Export:
    """Makes the files for all platforms. A failure stays with its own platforms, and the others go on."""

    def __init__(self, args: argparse.Namespace, path: Path, found: Sequence[Target]) -> None:
        self.args = _whole_film(args)
        self.path = path
        self.length = film_length(args.project_dir)
        self.wanted_loudness: LoudnessTarget | None = None
        self.results = {target.name: Result(target) for target in found}

    def name_conflicts(self) -> None:
        """Warn before the render about everything that a platform could refuse."""
        for result in self.results.values():
            settings = result.target.settings
            conflicts = settings.platform.conflicts(settings.size)
            result.warnings = conflicts + film_conflicts(settings.platform, settings.ratio, self.length)
            for conflict in result.warnings:
                console.warning(conflict)

    def _attempt(self, what: str, results: Sequence[Result], step: Callable[[], object]) -> None:
        try:
            step()
        except (RuntimeError, ValueError, OSError) as error:
            console.error(error)
            for result in results:
                result.failed.append(what)

    def make_all(self, pictures: Sequence[Picture], sources: export_files.Sources) -> None:
        if len(pictures) > 1:
            places = "some texts stand in another place for some of the platforms"
            console.show(f"Note: {places}, so {len(pictures)} films are rendered.")
        for number, picture in enumerate(pictures, 1):
            if len(pictures) > 1:
                names = listed(tuple(target.name for target in picture.targets), "and")
                console.show(f"\nFilm {number} of {len(pictures)}: for {names}")
            self._make(picture, sources)

    def _make(self, picture: Picture, sources: export_files.Sources) -> None:
        """Make the films of one picture, and then the files next to them."""
        results = [self.results[target.name] for target in picture.targets]
        with console.part() as details, console.noted_warnings() as noted:
            self._attempt(FILM, results, partial(self._render, picture, results))
            made = [result for result in results if result.facts is not None]
            if made:
                self._attempt(CHECKS, made, partial(self._check, picture, made))
        for result in results:
            result.details = details
            result.warnings += [message for message in noted if concerns(message, result.target.name)]
        with work_folder("reels-cover-") as folder:
            for result in made:
                self._save_files(result, sources, folder)

    def _render(self, picture: Picture, results: Sequence[Result]) -> None:
        """Render the first film and make the others from it."""
        first, *others = results
        self.wanted_loudness = render.make_film(self.args, self.path, first.target.film, picture.settings)
        self._finish(first, RENDERED)
        for result in others:
            self._attempt(FILM, [result], partial(self._make_from, results, result))

    def _finish(self, result: Result, made: str) -> None:
        result.made, result.facts = made, versions.measure(result.target.film, with_loudness=False)

    def _check(self, picture: Picture, made: Sequence[Result]) -> None:
        """Check once what is the same in all films of one picture."""
        progress.start("checks")
        film, wanted = made[0].target.film, self.wanted_loudness
        code, loudness = render.check_film(self.args, self.path, film, picture.settings, wanted)
        for result in made:
            result.loudness = loudness
            result.failed += [LOUDNESS] if code else []

    def _make_from(self, results: Sequence[Result], result: Result) -> None:
        """Copy a finished film of the same size, or make the largest one smaller."""
        wanted, settings = result.target, result.target.settings
        done = [other.target for other in results if other.facts is not None]
        same = next((target for target in done if target.settings.size == settings.size), None)
        if same is not None:
            with replacing(wanted.film) as unfinished:
                versions.link_or_copy(same.film, unfinished)
            self._finish(result, COPIED)
            console.success(f"copied the film of {same.name} for {wanted.name}, without a new render: {wanted.film}")
            return
        progress.start("encoding", round((self.length or 0) * settings.fps))
        resize(done[0].film, wanted.film, settings.fps, settings.size, settings.quality)
        self._finish(result, ENCODED)
        console.success(f"encoded the film of {done[0].name} again for {wanted.name}, {settings.size}: {wanted.film}")

    def _save_files(self, result: Result, sources: export_files.Sources, folder: Path) -> None:
        target, project = result.target, self.args.project_dir
        steps: dict[str, Callable[[], Path | None]] = {
            "cover": partial(export_files.save_cover, sources, target, folder),
            "captions": partial(export_files.save_captions, sources, target),
            "post text": partial(export_files.save_post_text, project, target),
        }
        with console.part(), console.noted_warnings() as noted:
            if render.report_file_size(target.film, target.settings.platform):
                result.failed.append("file size")
            for name, step in steps.items():
                self._attempt(name, [result], partial(self._save, result, name, step))
        result.warnings += noted
        console.success(f"files for {target.name}: {listed((FILM, *result.files), 'and')} in {target.folder}")

    def _save(self, result: Result, name: str, step: Callable[[], Path | None]) -> None:
        if (file := step()) is not None:
            result.files[name] = file
            console.wrote(file)


def _show_settings(found: Sequence[Target]) -> None:
    """Name equal settings only once, with all the platforms that have them."""
    names: dict[str, list[str]] = {}
    for target in found:
        names.setdefault(str(target.settings), []).append(target.name)
    lines = [f"Settings for {listed(tuple(group), 'and')}: {settings}" for settings, group in names.items()]
    values = {target.name: json_data.render_settings(target.settings) for target in found}
    console.show("\n".join(lines), settings=values)


@console.progress()
def _export(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    path = render.film_file(args)
    found = export_plan.targets(args)
    export_plan.require_valid(project, found)
    export_plan.require_writable(path, found)
    require_ffmpeg()
    console.provide(project=project, film_file=path)
    _show_settings(found)
    for problem in found[0].settings.footage_warnings:
        console.warning(problem)
    export = Export(args, path, found)
    params.choose(export.args, path)
    export.name_conflicts()
    sources = export_files.find(args, path, found)
    export.make_all(export_plan.pictures(path, found), sources)
    results = list(export.results.values())
    export_results.show(results)
    return export_results.report(results, results_place(project))


def register(commands: Commands) -> None:
    export = commands.add_parser("export", help="make a folder with the film, cover and texts for every platform")
    export.add_argument("project_dir", type=Path)
    names = ", ".join(name for name, platform in PLATFORMS.items() if not platform.covers)
    export.add_argument(
        "--platform",
        type=export_plan.platform_list,
        metavar="LIST",
        help=f"platforms with commas between them: {names} (default: platform in reel.json)",
    )
    export.add_argument("--cover-at", type=float, metavar="SECOND", help="moment of the film for the cover")
    render.add_settings(export)
    export.add_argument("--keep", action="store_true", help="also save every rendered film as a version")
    export.set_defaults(handler=_export)
