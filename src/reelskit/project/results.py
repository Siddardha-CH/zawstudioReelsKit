"""Names the folder and the files that hold the results of a project."""

from __future__ import annotations

import os
from pathlib import Path

from reelskit.defaults import choose
from reelskit.delivery.freshness import RESULTS
from reelskit.project.results_owner import claim, refuse_other_project


def project_name(project: Path) -> str:
    """Name a project after its folder, also when the path is ``.`` or ends with ``..``."""
    return os.path.basename(os.path.abspath(project))


def results_place(project: Path) -> Path:
    """Return ``out`` in the project, or a folder with its name when ``reels.toml`` sets ``output``.

    Results between the sources of a project would count as its files, and every film would look outdated.
    The folder in ``output`` can still belong to another project, so only a name comes from here.
    """
    output = choose("output")
    if output.value is None:
        return project / RESULTS
    folder: Path = output.value / project_name(project)
    if Path(os.path.abspath(folder)).is_relative_to(os.path.abspath(project)):
        place = output.source.removeprefix("set in ")
        raise ValueError(f"{place}: output puts the results of {project} between its own files, choose another folder")
    return folder


def results_folder(project: Path) -> Path:
    """Return the folder to read results from. One that another project uses is refused."""
    folder = results_place(project)
    if folder != project / RESULTS:
        refuse_other_project(folder, project)
    return folder


def claim_results(project: Path) -> Path:
    """Return the folder to write results to. In ``output`` it belongs to this project from now on.

    A command calls it before its work, so nobody waits for a render that has no place.
    """
    folder = results_place(project)
    if folder != project / RESULTS:
        claim(folder, project)
    return folder


def finished_film(project: Path) -> Path:
    return results_folder(project) / f"{project_name(project)}.mp4"
