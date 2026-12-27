"""JSON Schema of the data files, which gives an editor the names, limits and descriptions of their fields.

It uses draft 7, the newest one that VS Code supports in full.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import MISSING, Field, fields, is_dataclass
from types import NoneType, UnionType
from typing import Any, cast, get_args, get_origin, get_type_hints

from reelskit.delivery.profiles import RATIOS
from reelskit.film.spec import FilmSpec
from reelskit.motion.spec import MotionSpec
from reelskit.motion.timeline import TimelineFile
from reelskit.project.captions import CaptionFile
from reelskit.project.config import ReelConfig
from reelskit.project.field_rules import FIELDS, OBJECTS, Schema
from reelskit.schema import SCHEMA_FIELD

DIALECT = "http://json-schema.org/draft-07/schema#"
VERSION = 1
ADDRESS = f"https://zawstudiodev.github.io/zawstudioReelsKit/schemas/v{VERSION}/"
DOCS = "https://github.com/zawstudiodev/zawstudioReelsKit/blob/master/docs/architecture/02-pipeline.md"
FILES: dict[str, type] = {
    "reel.json": ReelConfig,
    "motion.json": MotionSpec,
    "film.json": FilmSpec,
    "captions.json": CaptionFile,
    "timeline.json": TimelineFile,
}
_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}
_REPLACES_THE_TYPE = {"anyOf", "enum", "type"}


def schema_name(file: str) -> str:
    """Return the file name of a schema. It differs from the data file, so saving it never replaces a film."""
    return f"{file.removesuffix('.json')}.schema.json"


def address(file: str) -> str:
    """Return the name of a schema for ``$id``. It is also its place on the project page, once that is published."""
    return ADDRESS + schema_name(file)


def _type(kind: Any, shared: dict[str, Schema]) -> Schema:
    """Translate the type of a field. A dataclass becomes a shared definition, and ``object`` allows any value.

    A mapping of dataclasses holds one entry for each shape of a film.
    """
    if get_origin(kind) is Mapping:
        entry = _type(get_args(kind)[1], shared)
        if "$ref" not in entry:
            return {"type": "object"}
        return {"type": "object", "properties": dict.fromkeys(RATIOS, entry), "additionalProperties": False}
    if get_origin(kind) is tuple:
        items = get_args(kind)
        if items[-1] is Ellipsis:
            return {"type": "array", "items": _type(items[0], shared)}
        return {"type": "array", "items": [_type(item, shared) for item in items], "minItems": len(items)}
    if is_dataclass(kind):
        cls = cast("type", kind)
        name = cls.__name__
        if name not in shared:
            shared[name] = {}
            shared[name] = _object(cls, shared)
        return {"$ref": f"#/definitions/{name}"}
    return {"type": _TYPES[kind]} if kind in _TYPES else {}


def _with_null(schema: Schema) -> Schema:
    """Allow ``null`` too, which reels reads like a missing field."""
    if "enum" in schema:
        return schema | {"enum": [*schema["enum"], None]}
    if isinstance(schema.get("type"), str):
        return schema | {"type": [schema["type"], "null"]}
    choices = schema.get("anyOf") or [{"$ref": schema["$ref"]}]
    return {key: value for key, value in schema.items() if key != "$ref"} | {"anyOf": [*choices, {"type": "null"}]}


def _rule(cls: type, name: str) -> Schema:
    """Find the rule of a field, also one of a parent class. A field without a rule leads to its documentation."""
    known = (FIELDS.get(owner, {}).get(name) for owner in cls.__mro__)
    return next((rule for rule in known if rule), {"description": f"The field {name} is described in {DOCS}"})


def _field(cls: type, field: Field[Any], kind: Any, shared: dict[str, Schema]) -> Schema:
    rule = _rule(cls, field.name)
    optional = isinstance(kind, UnionType)
    if optional:
        kind = next(option for option in get_args(kind) if option is not NoneType)
    schema = rule if _REPLACES_THE_TYPE & rule.keys() else _type(kind, shared) | rule
    if isinstance(field.default, (str, int, float)):
        schema = {"default": field.default} | schema
    schema = {key: value for key, value in schema.items() if key != "default" or value is not None}
    return _with_null(schema) if optional else schema


def _object(cls: type, shared: dict[str, Schema]) -> Schema:
    hints = get_type_hints(cls)
    needed = [item.name for item in fields(cls) if item.default is MISSING and item.default_factory is MISSING]
    return {
        "type": "object",
        "properties": {item.name: _field(cls, item, hints[item.name], shared) for item in fields(cls)},
        "required": needed,
        "additionalProperties": False,
    } | OBJECTS.get(cls, {})


def build_schema(file: str) -> Schema:
    """Return the schema of one data file."""
    shared: dict[str, Schema] = {}
    content = _object(FILES[file], shared)
    address_field = {
        SCHEMA_FIELD: {"type": "string", "description": "Address or path of this schema, only for your editor."}
    }
    return {
        "$schema": DIALECT,
        "$id": address(file),
        "title": f"{file} of ZAWStudio Reels Kit",
        "description": f"Every field is explained in {DOCS}",
        **content,
        "properties": address_field | content["properties"],
        "definitions": shared,
    }
