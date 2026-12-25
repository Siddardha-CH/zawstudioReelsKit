from __future__ import annotations

import codecs
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

KNOWN_EVENTS = frozenset(
    {
        "project_created",
        "check_passed",
        "check_failed",
        "render_started",
        "render_finished",
        "render_failed",
        "loudness_measured",
        "webhook_received",
        "publish_requested",
    }
)
SENSITIVE_PARTS = ("mail", "phone", "token", "password", "secret", "address")
SENSITIVE_WORDS = frozenset({"ip", "ipv4", "ipv6"})
_PROPERTY_KEY = re.compile(r"^[a-z][a-z0-9_]*$")


def _is_sensitive(key: str) -> bool:
    return not SENSITIVE_WORDS.isdisjoint(key.split("_")) or any(part in key for part in SENSITIVE_PARTS)


@dataclass(frozen=True, slots=True)
class Event:
    """Analytics event that rejects property keys likely to hold personal data or secrets."""

    name: str
    project: str
    properties: Mapping[str, str | int | float | bool] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if self.name not in KNOWN_EVENTS:
            raise ValueError(f"unknown event: {self.name}. Add it to KNOWN_EVENTS and to the documentation.")
        for key, value in self.properties.items():
            if not _PROPERTY_KEY.match(key):
                raise ValueError(f"invalid property key: {key}")
            if _is_sensitive(key):
                raise ValueError(f"property '{key}' may hold sensitive data and is not allowed")
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError(f"property '{key}' must be text, a number or a boolean")
        if self.occurred_at.tzinfo is None:
            raise ValueError("the event time needs a time zone")

    def to_record(self) -> dict[str, Any]:
        return {
            "event": self.name,
            "project": self.project,
            "occurred_at": self.occurred_at.astimezone(UTC).isoformat(timespec="seconds"),
            "properties": dict(self.properties),
        }


class EventLog:
    """Append-only JSON Lines log kept on the local disk."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, event: Event) -> None:
        """Add one line. Half of an emoji from a name that was cut has no UTF-8 form, so it becomes a JSON escape."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        start = "" if self._ends_with_newline() else "\n"
        with self.path.open("a", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(start + json.dumps(event.to_record(), ensure_ascii=False, sort_keys=True) + "\n")

    def read(self) -> list[dict[str, Any]]:
        return self.read_checked().records

    def read_checked(self) -> EventRecords:
        """Return the readable events and the numbers of the lines that are not a complete event."""
        if not self.path.exists():
            return EventRecords([], [])
        records: list[dict[str, Any]] = []
        damaged: list[int] = []
        for number, raw in enumerate(self.path.read_bytes().removeprefix(codecs.BOM_UTF8).split(b"\n"), start=1):
            if not raw.strip():
                continue
            record = _parse(raw)
            if record is None:
                damaged.append(number)
            else:
                records.append(record)
        return EventRecords(records, damaged)

    def _ends_with_newline(self) -> bool:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return True
        with self.path.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            return handle.read(1) == b"\n"


@dataclass(frozen=True, slots=True)
class EventRecords:
    records: list[dict[str, Any]]
    damaged_lines: list[int]


def _parse(raw: bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None
