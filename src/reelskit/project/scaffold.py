from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from reelskit.defaults import choose
from reelskit.delivery.profiles import AUTO
from reelskit.project.config import default_config
from reelskit.schema import read_object

FOLDERS = ("assets", "data", "film", "out", "video")
PACKED_SAMPLE = Path("project") / "sample"
CLONED_SAMPLE = Path("templates") / "project"
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_BRIEF = """# Brief: {slug}

- Goal (reach / leads / portfolio):
- Length (seconds):
- Tone:
- Footage and materials you already have:
- Main idea in one sentence:
"""


def sample_folder() -> Path:
    """Return the sample project. The build packs it next to the code, a clone keeps it in ``templates``."""
    package = Path(__file__).resolve().parents[1]
    packed = package / PACKED_SAMPLE
    return packed if packed.is_dir() else package.parents[1] / CLONED_SAMPLE


def run_folder(project: Path) -> Path:
    """Return the folder to run reels in: the current one, or the parent of a project that lies outside of it.

    The motion engine serves only the folder where it runs. Links are not followed, because it opens files through them.
    """
    path = Path(os.path.abspath(project))
    current = Path.cwd()
    return current if path.is_relative_to(current) else path.parent


def path_from_run_folder(project: Path) -> str:
    return Path(os.path.abspath(project)).relative_to(run_folder(project)).as_posix()


def _write_json(path: Path, content: dict[str, Any]) -> None:
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def scaffold(projects_root: Path, slug: str, content: str = AUTO, platform: str | None = None) -> Path:
    """Create a new reel project with a sample film that renders at once, and return its directory."""
    if not _SLUG.match(slug):
        raise ValueError("a slug may contain only lowercase letters, digits and hyphens, e.g. `summer-in-gdansk`")
    target = projects_root / slug
    if target.exists():
        raise FileExistsError(f"project already exists: {target}")
    sample = sample_folder()
    film = read_object(sample / "data" / "motion.json")
    for folder in FOLDERS:
        (target / folder).mkdir(parents=True)
    shutil.copytree(sample / "film", target / "film", dirs_exist_ok=True)
    page = f"{path_from_run_folder(target)}/film/index.html"
    _write_json(target / "data" / "motion.json", film | {"page": page})
    config = default_config(slug, content, platform or choose("platform").value) | {"duration_s": film["duration"]}
    _write_json(target / "data" / "reel.json", config)
    (target / "brief.md").write_text(_BRIEF.format(slug=slug), encoding="utf-8")
    return target
