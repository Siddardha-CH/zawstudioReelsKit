"""Compares a film with the limits of its platform, and tells how far these limits can be trusted."""

from __future__ import annotations

from datetime import date

from reelskit.delivery.profiles import NOT_PUBLISHED, Platform, Ratio
from reelskit.standards import PLATFORM_MAX_AGE_DAYS


def listed(names: tuple[str, ...], word: str) -> str:
    *first, last = names
    return f"{', '.join(first)} {word} {last}" if first else last


def film_conflicts(platform: Platform, ratio: Ratio, length: float | None) -> list[str]:
    """Return the reasons why the platform could refuse a film of this shape and length, whatever its output size."""
    found: list[str] = []
    uploads = f" {platform.limits_for}" if platform.limits_for else ""
    if length is not None and platform.min_s is not None and length < platform.min_s:
        found.append(f"the film is {length:g} s long, {platform.name} needs at least {platform.min_s:g} s{uploads}")
    if length is not None and platform.max_s is not None and length > platform.max_s:
        found.append(f"the film is {length:g} s long, the limit for {platform.name} is {platform.max_s:g} s{uploads}")
    if platform.ratios and ratio.name not in platform.ratios:
        found.append(f"the film is {ratio.name}, {platform.name} asks for {listed(platform.ratios, 'or')}{uploads}")
    return found


def origin(platform: Platform) -> list[str]:
    """Tell which platforms a shared profile stands for, and whose zones a platform without its own numbers gets."""
    if platform.covers:
        others = "choose another platform for its own limits"
        return [f"the platform {platform.name} stands for {listed(platform.covers, 'and')}, {others}"]
    if platform.zones_basis == NOT_PUBLISHED:
        return [f"{platform.name} publishes no covered zones, so the kit uses the ones of the platform all"]
    return []


def outdated(platform: Platform, today: date) -> list[str]:
    """Warn when nobody has compared the profile with its sources for more than six months."""
    if (today - platform.checked).days <= PLATFORM_MAX_AGE_DAYS:
        return []
    advice = "update reelskit or compare them with the sources in `reels profiles`"
    age = f"were read on {platform.checked}, more than six months ago"
    return [f"the limits of the platform {platform.name} {age}, and can be out of date: {advice}"]
