"""What the common licenses of assets ask for. It helps to write credits and is not legal advice."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

OWN_WORK = "own work"
KIT_LICENSE = "MIT (ZAWStudio Reels Kit)"
_CREATIVE_COMMONS = "https://creativecommons.org"


@dataclass(frozen=True, slots=True)
class License:
    """The rules of one license. ``link`` leads to its text and is empty when there is none or it is not certain."""

    name: str
    link: str = ""
    needs_author: bool = False
    commercial_use: bool = True
    changes: bool = True
    share_alike: bool = False
    known: bool = True


LICENSES = {
    item.name: item
    for item in (
        License("CC BY", f"{_CREATIVE_COMMONS}/licenses/by/", needs_author=True),
        License("CC BY-SA", f"{_CREATIVE_COMMONS}/licenses/by-sa/", needs_author=True, share_alike=True),
        License("CC BY-NC", f"{_CREATIVE_COMMONS}/licenses/by-nc/", needs_author=True, commercial_use=False),
        License("CC BY-ND", f"{_CREATIVE_COMMONS}/licenses/by-nd/", needs_author=True, changes=False),
        License(
            "CC BY-NC-SA",
            f"{_CREATIVE_COMMONS}/licenses/by-nc-sa/",
            needs_author=True,
            commercial_use=False,
            share_alike=True,
        ),
        License(
            "CC BY-NC-ND",
            f"{_CREATIVE_COMMONS}/licenses/by-nc-nd/",
            needs_author=True,
            commercial_use=False,
            changes=False,
        ),
        License("CC0 1.0", f"{_CREATIVE_COMMONS}/publicdomain/zero/1.0/"),
        License("Public Domain Mark 1.0", f"{_CREATIVE_COMMONS}/publicdomain/mark/1.0/"),
        License("public domain"),
        License("SIL Open Font License 1.1", "https://openfontlicense.org/open-font-license-official-text/"),
        License(OWN_WORK),
        License(KIT_LICENSE, "https://opensource.org/license/mit"),
    )
}
VERSIONS = ("1.0", "2.0", "2.5", "3.0", "4.0")
_WITHOUT_COUNTRIES = "4.0"
_SPELLINGS = {
    r"creative\s*commons": "cc",
    r"\battribution": "by",
    r"non[-\s]?commercial": "nc",
    r"no[-\s]?deriv(?:ative)?s?(?:\s+works)?\b": "nd",
    r"share[-\s]?alike": "sa",
    r"\bzero\b": "0",
}
_ATTRIBUTION = re.compile(
    r"(?P<cc>^|\bcc\W*(?:org/licenses/|licen[cs]e\W+)?)by(?P<rules>(?:\W+(?:nc|nd|sa))*)\b"
    r"(?:\W+v?(?P<version>\d(?:\.\d)?)(?!\d))?(?P<late>(?:\W+(?:nc|nd|sa)\b)*)(?:\W+(?P<country>[a-z]{2,3})\W*$)?"
)
_OTHERS = {
    r"\bcc\W*(?:org/publicdomain/)?0\b": "CC0 1.0",
    r"org/publicdomain/mark\b|\bpublic domain mark\b|\bpdm\b": "Public Domain Mark 1.0",
    r"^(?!.*\bno[nt](?:\W+\w+){0,2}\W+public\b).*\bpublic\W?domain\b": "public domain",
    r"\bofl\b|\bopen font licen[cs]e\b": "SIL Open Font License 1.1",
    r"^(?:my |our )?own(?: work\b.*)?$": OWN_WORK,
    r"^mit \(zawstudio reels kit\)$": KIT_LICENSE,
}


def _attribution(found: re.Match[str]) -> License | None:
    """Build a Creative Commons license from its parts. Without the words "CC", a lone "by" is only an author."""
    rules, version, country = found["rules"] + found["late"], found["version"], found["country"]
    if not (found["cc"] or rules or version):
        return None
    name = "-".join(["CC BY", *(rule.upper() for rule in ("nc", "sa", "nd") if rule in rules)])
    if (terms := LICENSES.get(name)) is None:
        return None
    version = version if version is None or "." in version else f"{version}.0"
    if version not in VERSIONS:
        return replace(terms, link="")
    if country and version != _WITHOUT_COUNTRIES:
        return replace(terms, name=f"{name} {version} {country.upper()}", link=f"{terms.link}{version}/{country}/")
    return replace(terms, name=f"{name} {version}", link=f"{terms.link}{version}/")


def read_license(text: str) -> License:
    """Recognize a license by a common spelling of its name or by its address on creativecommons.org."""
    words = " ".join(text.lower().split())
    for spelling, short in _SPELLINGS.items():
        words = re.sub(spelling, short, words)
    if (found := _ATTRIBUTION.search(words)) and (terms := _attribution(found)):
        return terms
    name = next((name for pattern, name in _OTHERS.items() if re.search(pattern, words)), None)
    return LICENSES[name] if name else License(" ".join(text.split()), known=False)
