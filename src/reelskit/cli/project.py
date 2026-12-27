from __future__ import annotations

import argparse
from pathlib import Path

from reelskit import doctor
from reelskit.cli import console, json_data, safe_area
from reelskit.cli.arguments import Commands
from reelskit.cli.beats import show_distances
from reelskit.cli.checks import name_access
from reelskit.cli.overview import record_check
from reelskit.delivery.profiles import AUTO, CONTENT, PLATFORMS
from reelskit.motion.spec import load_spec
from reelskit.project import workspace
from reelskit.project.config import check_project, warnings
from reelskit.project.loudness_target import planned_target
from reelskit.project.scaffold import path_from_run_folder, run_folder, scaffold


def _next_steps(project: Path) -> str:
    """Tell how to get from a new project to a film, starting with what this computer or folder still needs."""
    folder, path = run_folder(project), path_from_run_folder(project)
    argument = f'"{path}"' if " " in path else path
    steps = [
        f"run `reels render {argument}`",
        "fill in brief.md and change the animation in film/",
        f"run `reels check {argument}` before the next render",
    ]
    if not doctor.check_packages().ok:
        steps.insert(0, "run `reels doctor` and install what it names, because the sample animation needs it")
    if folder != Path.cwd():
        steps.insert(0, f"open a terminal in {folder}, because reels finds this film only from there")
    return "\n".join(f"  {number}. {step}" for number, step in enumerate(steps, 1))


def _init(args: argparse.Namespace) -> int:
    root: Path | None = args.projects_root
    target = scaffold(root or workspace.PROJECTS, args.slug, args.content, args.platform)
    if root is None:
        workspace.prepare(Path.cwd())
    console.success(f"project created: {target}")
    print(f"It already has a short sample film. Next steps:\n{_next_steps(target)}")
    return 0


def _check(args: argparse.Namespace) -> int:
    problems = check_project(args.project_dir)
    motion = args.project_dir / "data" / "motion.json"
    if not problems and motion.is_file():
        name_access(load_spec(motion))
    notes = [] if problems else warnings(args.project_dir)
    for note in notes:
        console.warning(note)
    target = None if problems else planned_target(args.project_dir)
    if target:
        console.success(f"loudness {target}")
    if args.beats and not problems:
        show_distances(args.project_dir)
    if args.deep and not problems:
        problems = safe_area.film_problems(args.project_dir)
    console.provide(**json_data.checked_project(args.project_dir, problems, notes, target))
    record_check(args.project_dir, problems)
    return console.report(problems, "configuration and margins are valid")


def register(commands: Commands) -> None:
    init = commands.add_parser("init", help="create a new reel project with a sample film")
    init.add_argument("slug", help="folder name, e.g. summer-in-gdansk")
    init.add_argument("--projects-root", type=Path, help="folder with projects (default: work/projects)")
    init.add_argument("--content", choices=(AUTO, *CONTENT), default=AUTO, help="kind of film, see `reels profiles`")
    init.add_argument("--platform", choices=tuple(PLATFORMS), default="all", help="where the film will be published")
    init.set_defaults(handler=_init)

    check = commands.add_parser("check", help="check the configuration and margins of a project")
    check.add_argument("project_dir", type=Path)
    check.add_argument("--deep", action="store_true", help="also look for text outside the safe area of motion.json")
    check.add_argument("--beats", action="store_true", help="show how far the scene changes are from the beats")
    check.set_defaults(handler=_check)
