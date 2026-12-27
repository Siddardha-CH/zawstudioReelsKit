from __future__ import annotations

import argparse
import contextlib
from functools import partial
from pathlib import Path

from reelskit.cli import checks, console, project, ratio, render
from reelskit.cli.arguments import Commands
from reelskit.delivery.file_type import require_type
from reelskit.delivery.watching import ChangedError, Watcher
from reelskit.motion import render as motion_render


class _Session:
    """One ``reels watch``. It keeps the last check, because only that one is saved when the watch ends."""

    def __init__(self, args: argparse.Namespace, watcher: Watcher, sheets: motion_render.Sheets | None) -> None:
        self._args, self._watcher = args, watcher
        self._draw = None if sheets is None else partial(sheets.draw, check=watcher.require_unchanged)
        self._last: tuple[argparse.Namespace, ratio.Found] | None = None

    def refresh(self) -> None:
        """Check the project and draw its sheet. A mistake in the film is printed, and the watch goes on.

        The options are copied, because a command keeps the values of ``--params`` after it has read them once.
        """
        args = argparse.Namespace(**vars(self._args))
        with contextlib.suppress(ChangedError):
            try:
                found = project.examine(args)
                self._last = args, found
                if project.conclude(args, found) == 0:
                    self._watcher.require_unchanged()
                    render.save_sheet(args, checks.require_engine_file(args.project_dir), self._draw)
            except (RuntimeError, ValueError, OSError) as error:
                self._watcher.require_unchanged()
                console.error(error)

    def save_result(self) -> None:
        if self._last is not None:
            project.save_result(*self._last)


def _watch(args: argparse.Namespace) -> int:
    path = checks.require_engine_file(args.project_dir)
    if args.out:
        require_type(args.out, ".png")
    render.explain_zones(args, path)
    given = [file for file in (args.params,) if file is not None]
    watcher = Watcher(args.project_dir, Path.cwd(), given, [args.out] if args.out else [])
    is_animated = path.name == "motion.json"
    with motion_render.open_sheets() if is_animated else contextlib.nullcontext() as sheets:
        session = _Session(args, watcher, sheets)
        try:
            while True:
                session.refresh()
                console.show(f"Watching {args.project_dir}, Ctrl+C ends it.")
                watcher.wait()
        finally:
            session.save_result()


def register(commands: Commands) -> None:
    watch = commands.add_parser("watch", help="check a project and refresh its review sheet after each saved change")
    render.add_sheet_options(watch)
    watch.set_defaults(handler=_watch, beats=False, deep=False)
