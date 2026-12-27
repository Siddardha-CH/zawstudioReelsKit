"""Names the platforms in front of a message that only some platforms of an export have."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from reelskit.delivery.platform_limits import listed
from reelskit.delivery.profiles import PLATFORMS

_NAME = f"(?:{'|'.join(PLATFORMS)})"
_LABEL = re.compile(rf"^for ({_NAME}(?:(?:, | and ){_NAME})*): ")


def labelled(found: Mapping[str, Sequence[str]]) -> list[str]:
    """Return the messages of all platforms, each one once. A message that every platform has gets no name."""
    owners: dict[str, list[str]] = {}
    for platform, messages in found.items():
        for message in dict.fromkeys(messages):
            owners.setdefault(message, []).append(platform)
    return [
        message if len(names) == len(found) else f"for {listed(tuple(names), 'and')}: {message}"
        for message, names in owners.items()
    ]


def without_label(message: str) -> str:
    return _LABEL.sub("", message)


def concerns(message: str, platform: str) -> bool:
    """Tell whether a message belongs to the platform. One without a name belongs to all of them."""
    label = _LABEL.match(message)
    return label is None or platform in re.split(", | and ", label[1])
