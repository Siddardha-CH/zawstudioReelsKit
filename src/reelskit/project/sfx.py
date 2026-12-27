"""Saves built-in sound effects in a project, each with the manifest entry that `reels check` and `reels credits` read.

Only this command uses the folder, so its manifest never stands between another file and the manifest of that file.
"""

from __future__ import annotations

import importlib.util
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from reelskit.motion.render import packages_fix
from reelskit.project.assets import MANIFEST_NAME, AssetRecord, load_manifest, save_manifest, sha256_file
from reelskit.project.licenses import KIT_LICENSE

FOLDER = Path("assets") / "sfx" / "kit"
MANIFEST = FOLDER / MANIFEST_NAME
AUTHOR = "ZAWStudio contributors"
PACKAGES = ("numpy", "scipy")


@dataclass(frozen=True, slots=True)
class SavedEffect:
    """``loudest_s`` counts from the start of the sound."""

    name: str
    seed: int
    file: Path
    length_s: float
    loudest_s: float


def _require_packages() -> None:
    if missing := [name for name in PACKAGES if importlib.util.find_spec(name) is None]:
        raise RuntimeError(f"missing packages: {', '.join(missing)}. Run: {packages_fix()}")


def write(name: str, seed: int, folder: Path) -> SavedEffect:
    """Make the effect and write ``<name>-<seed>.wav``. A file with other content is never replaced."""
    _require_packages()
    from reelskit.sound.mix import write_wav
    from reelskit.sound.recipes import effect, loudest
    from reelskit.sound.synth import SR

    sound, target = effect(name, seed), folder / f"{name}-{seed}.wav"
    with tempfile.TemporaryDirectory(prefix="reels-sfx-") as temporary:
        content = write_wav(Path(temporary) / target.name, sound).read_bytes()
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    elif target.read_bytes() != content:
        raise FileExistsError(f"{target} is another file and stays as it is, choose another --seed or rename that file")
    return SavedEffect(name, seed, target, round(len(sound) / SR, 3), round(loudest(sound), 3))


def _entry(effect: SavedEffect) -> AssetRecord:
    return AssetRecord(
        id=f"sfx-{effect.file.stem}",
        kind="music",
        path=effect.file.name,
        sha256=sha256_file(effect.file),
        license=KIT_LICENSE,
        source=f"made by reels sfx add {effect.name} --seed {effect.seed}",
        tags=("effect", effect.name),
        extra={"author": AUTHOR},
    )


def add(name: str, seed: int, project: Path) -> SavedEffect:
    """Save the effect with its license in the project. An entry that is already there keeps what a person wrote."""
    folder = project / FOLDER
    records = load_manifest(folder)
    effect = write(name, seed, folder)
    entry = _entry(effect)
    if any(record.path == entry.path for record in records):
        records = [replace(item, sha256=entry.sha256) if item.path == entry.path else item for item in records]
    else:
        records.append(entry)
    save_manifest(folder, records)
    return effect
