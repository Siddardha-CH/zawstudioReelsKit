"""Builds the credits of a film from the asset manifests and says what the licenses ask for."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from reelskit.project.assets import MANIFEST_NAME, AssetRecord, find_record, sha256_file
from reelskit.project.licenses import LICENSES, OWN_WORK, License, read_license
from reelskit.project.workspace import ASSETS

LICENSE_OPTIONAL = frozenset({"brand", "copy"})
NO_LICENSE = frozenset({"", "unknown"})


@dataclass(frozen=True, slots=True)
class Credit:
    """One file of a film with everything that its credit needs."""

    file: Path
    license: License
    title: str
    kind: str = ""
    author: str = ""
    source: str = ""


class Review(NamedTuple):
    """The credits are complete only when there are no problems."""

    credits: list[Credit]
    problems: list[str]
    warnings: list[str]


def _one_line(value: object) -> str:
    """Return a text field of the manifest without line breaks. A value that is not text counts as empty."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def _has_license(record: AssetRecord) -> bool:
    return record.license.strip().lower() not in NO_LICENSE


def _credit(file: Path, record: AssetRecord) -> Credit:
    return Credit(
        file=file,
        license=read_license(record.license if _has_license(record) else OWN_WORK),
        title=_one_line(record.extra.get("title")) or file.stem,
        kind=record.kind,
        author=_one_line(record.extra.get("author")),
        source=_one_line(record.source),
    )


def _entry_problems(credit: Credit, record: AssetRecord, manifest: Path) -> list[str]:
    name, entry = credit.file.as_posix(), f"its entry in {manifest.as_posix()}"
    if not _has_license(record) and record.kind not in LICENSE_OPTIONAL:
        return [f"{name} has no license: write it in the `license` field of {entry}"]
    if credit.license.needs_author and not credit.author:
        return [f"{name} needs its author for {credit.license.name}: write the name in the `author` field of {entry}"]
    return []


def _missing_entries(files: Sequence[Path], root: Path, own: bool) -> list[str]:
    """Report each shared asset, but all other files in one message, because a project can be full of own pictures."""
    steps = f"run `reels assets scan` and write the license in {(ASSETS / MANIFEST_NAME).as_posix()}"
    problems = [
        f"{file.as_posix()} has no license: {'' if (root / file).exists() else 'put it back, '}{steps}"
        for file in files
        if file.is_relative_to(ASSETS)
    ]
    others = [file.as_posix() for file in files if not file.is_relative_to(ASSETS)]
    if others and not own:
        problems.append(
            f"these files have no license: {', '.join(others)}. Did you make them all yourself? Then add --own. "
            f"If not, move the files of other people to {ASSETS.as_posix()}, {steps}"
        )
    return problems


def _change_warnings(terms: License, music: bool) -> list[str]:
    """For Creative Commons, music that plays with a picture always makes a changed version of the music."""
    counts = ", and Creative Commons counts a film with this music as one" if music else ""
    found = []
    if not terms.changes:
        advice = "choose other music" if music else "use the file as it is"
        found.append(f"{terms.name} does not allow changed versions{counts}: {advice} or ask the author")
    if terms.share_alike:
        advice = "choose other music" if music else "use the file as it is"
        found.append(
            f"{terms.name} asks for the same license on changed versions{counts}: "
            f"publish the film under {terms.name} or {advice}"
        )
    return found


def _warnings(credit: Credit) -> list[str]:
    terms = credit.license
    found = _change_warnings(terms, credit.kind == "music")
    if not terms.known:
        found.append(f"the kit does not know the license '{terms.name}', read it and check that it allows this film")
    if not terms.commercial_use:
        found.append(f"{terms.name} does not allow commercial use, such as an advert or a film for a client")
    if terms.needs_author and not terms.link:
        found.append(f"no link to {terms.name}, write its version in the `license` field, for example CC BY 4.0")
    if terms.needs_author and not credit.source:
        found.append("no link to the original, write it in the `source` field")
    return [f"{credit.file.as_posix()}: {warning}" for warning in found]


def _doubts(file: Path, root: Path, record: AssetRecord, manifest: Path) -> list[str]:
    """Compare a file with the one that its entry describes. Music can be replaced under the same name.

    A recording can be deleted after `reels cut`, and then its entry is all that is left of it.
    """
    if not record.sha256.strip() or not (root / file).exists():
        return []
    name, entry = file.as_posix(), manifest.as_posix()
    try:
        same = sha256_file(root / file) == record.sha256.strip().lower()
    except OSError:
        advice = "Close the program that uses it"
        return [f"{name}: cannot be read, so nobody knows whether its entry in {entry} describes this file. {advice}"]
    if same:
        return []
    advice = "Check the title, author, source and license there, then run `reels assets scan`"
    return [
        f"{name}: the file changed after the last scan, so its entry in {entry} and this credit may belong to "
        f"another file. {advice}"
    ]


def review(files: Sequence[Path], root: Path, own: bool = False) -> Review:
    """Make a credit for every file. ``own`` says that the user made the files that no manifest knows."""
    entries = {file: find_record(root, file) for file in files}
    problems = _missing_entries([file for file, entry in entries.items() if entry is None], root, own)
    items: list[Credit] = []
    warnings: list[str] = []
    for file, entry in entries.items():
        if entry is None:
            items.append(Credit(file, LICENSES[OWN_WORK], file.stem))
        else:
            manifest, record = entry
            items.append(_credit(file, record))
            problems += _entry_problems(items[-1], record, manifest)
            warnings += _doubts(file, root, record, manifest)
        warnings += _warnings(items[-1])
    return Review(items, problems, warnings)


def _sentence(credit: Credit) -> str:
    """Name the title, author, source and license, as Creative Commons recommends."""
    author = f" by {credit.author}" if credit.author else ""
    source = f" ({credit.source})" if credit.source else ""
    link = f" ({credit.license.link})" if credit.license.link else ""
    what = f"{credit.kind.capitalize()}: " if credit.kind else ""
    return f'{what}"{credit.title}"{author}{source}, licensed under {credit.license.name}{link}'


def post_text(items: Sequence[Credit]) -> str:
    """Return one line for the post. A file under an unknown license is in it when its author is known."""
    named = [item for item in items if item.license.needs_author or (item.author and not item.license.known)]
    return "; ".join(dict.fromkeys(map(_sentence, named)))


def _item(number: int, credit: Credit) -> str:
    lines = [
        f'{number}. "{credit.title}"{f" ({credit.kind})" if credit.kind else ""}',
        f"Author: {credit.author}" if credit.author else "",
        f"Source: {credit.source}" if credit.source else "",
        ", ".join(filter(None, (f"License: {credit.license.name}", credit.license.link))),
    ]
    return "\n   ".join(filter(None, lines))


def full_text(items: Sequence[Credit]) -> str:
    """Return the text for the post and the list of all files."""
    if not items:
        return "Found no picture, video, sound or font files in this film, so there is nothing to credit."
    post = post_text(items) or "No file in this film needs a credit in the post."
    files = "\n".join(_item(number, item) for number, item in enumerate(items, 1))
    return f"Text for the post:\n{post}\n\nAll files in the film:\n{files}"
