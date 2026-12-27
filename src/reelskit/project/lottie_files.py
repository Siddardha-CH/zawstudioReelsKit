"""Tells an animation in the Lottie format from other JSON files, because both have the same ending."""

from __future__ import annotations

import json
from pathlib import Path

FIELDS = frozenset({"fr", "ip", "op", "layers"})


def is_lottie(file: Path) -> bool:
    """Look for the fields that ``lottie()`` of the motion library asks for."""
    if file.suffix.lower() != ".json":
        return False
    try:
        content = json.loads(file.read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return False
    return isinstance(content, dict) and content.keys() >= FIELDS
