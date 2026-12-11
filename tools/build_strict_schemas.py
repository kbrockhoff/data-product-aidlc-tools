#!/usr/bin/env python3
"""Generate the strict profile of each vendored official schema.

The official schemas leave most objects open, so a misspelled nested key is
accepted silently. The strict profile closes every object whose fields the
standard defines, and adds fields that the standard's prose defines but its
schema omits. Lint reports strict-profile failures under their own rule IDs,
separately from official-schema failures (spec FR-016).

    python tools/build_strict_schemas.py           # check committed output
    python tools/build_strict_schemas.py --write   # regenerate

How objects are closed: in every place a value can appear (the root, a
property, array items, a map value), the generator adds
``unevaluatedProperties: false`` when the schema there, followed through
``$ref`` and combinators, declares named properties and leaves extra
properties unconstrained. ``unevaluatedProperties`` sees through ``$ref`` and
``allOf`` (JSON Schema 2019-09 and later), so definitions composed from
several parts stay valid. Definitions and combinator branches are never
closed themselves, because closing a branch would reject properties declared
by its siblings. Free-form objects, which declare no properties, stay open.

Exit codes: 0 output is current (or was written), 1 output is stale, 2 error.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "packages" / "dpspec" / "src" / "dpspec" / "schemas"
OFFICIAL = SCHEMAS / "official"
STRICT = SCHEMAS / "strict"

Json = Any

# Keywords whose value is one schema in a value position.
VALUE_ONE = ("items", "additionalProperties", "contains", "propertyNames")
# Keywords whose value maps names to schemas in value positions.
VALUE_MAP = ("properties", "patternProperties")
# Keywords whose subschemas apply to the same instance (branches).
BRANCH_LIST = ("allOf", "anyOf", "oneOf")
BRANCH_ONE = ("not", "if", "then", "else")
OPENERS = ("additionalProperties", "unevaluatedProperties")

# Fields the standard's prose defines but its schema does not. Each patch
# replaces the schema at a JSON Pointer, with the reason recorded in the
# generated file. Keyed by the manifest path of the official schema.
PROSE_PATCHES: dict[str, list[dict[str, Json]]] = {
    "odpi-odps/4.2/odps.json": [
        {
            "pointer": "/properties/product/properties/license",
            "reason": (
                "ODPS 4.2 prose and examples key the license by language code"
                " (license.en), like product.details. The official schema does not"
                " check the license contents."
            ),
            "schema": {
                "type": "object",
                "minProperties": 1,
                "patternProperties": {"^[a-z]{2}$": {"$ref": "#/$defs/License"}},
                "additionalProperties": False,
            },
        }
    ],
}


class BuildError(RuntimeError):
    pass


def resolve(root: Json, ref: str) -> Json:
    if not ref.startswith("#"):
        raise BuildError(f"external $ref not supported: {ref}")
    node = root
    for part in ref[1:].split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def shape(root: Json, schema: Json, seen: frozenset[int] = frozenset()) -> tuple[bool, bool]:
    """Return (declares named properties, leaves extras explicitly open or typed).

    Follows ``$ref`` and branch keywords, because ``unevaluatedProperties`` at
    the use site sees the properties they evaluate.
    """
    if not isinstance(schema, dict) or id(schema) in seen:
        return False, False
    seen = seen | {id(schema)}
    declares = bool(schema.get("properties") or schema.get("patternProperties"))
    open_ = any(key in schema and schema[key] is not False for key in OPENERS)
    children: list[Json] = []
    if isinstance(schema.get("$ref"), str):
        children.append(resolve(root, schema["$ref"]))
    for key in BRANCH_LIST:
        children.extend(schema.get(key, []))
    for key in ("then", "else"):
        if key in schema:
            children.append(schema[key])
    for child in children:
        child_declares, child_open = shape(root, child, seen)
        declares = declares or child_declares
        open_ = open_ or child_open
    return declares, open_


def close(root: Json, schema: Json, *, value_position: bool) -> int:
    """Close objects in value positions below and at ``schema``. Return count."""
    if not isinstance(schema, dict):
        return 0
    closed = 0
    if value_position and not any(key in schema for key in OPENERS):
        declares, open_ = shape(root, schema)
        if declares and not open_:
            schema["unevaluatedProperties"] = False
            closed += 1
    for key in VALUE_ONE:
        if isinstance(schema.get(key), dict):
            closed += close(root, schema[key], value_position=True)
    if isinstance(schema.get("prefixItems"), list):
        for item in schema["prefixItems"]:
            closed += close(root, item, value_position=True)
    for key in VALUE_MAP:
        for sub in (schema.get(key) or {}).values():
            closed += close(root, sub, value_position=True)
    for key in BRANCH_LIST:
        for sub in schema.get(key, []):
            closed += close(root, sub, value_position=False)
    for key in BRANCH_ONE:
        if isinstance(schema.get(key), dict):
            closed += close(root, schema[key], value_position=False)
    for key in ("$defs", "definitions"):
        for sub in (schema.get(key) or {}).values():
            closed += close(root, sub, value_position=False)
    return closed


def apply_patches(schema: Json, patches: list[dict[str, Json]]) -> None:
    for patch in patches:
        parent_pointer, _, name = patch["pointer"].rpartition("/")
        parent = resolve(schema, "#" + parent_pointer)
        if name not in parent:
            raise BuildError(f"patch target {patch['pointer']} does not exist")
        parent[name] = copy.deepcopy(patch["schema"])


def build(official_path: str, official: Json) -> Json:
    strict = copy.deepcopy(official)
    patches = PROSE_PATCHES.get(official_path, [])
    apply_patches(strict, patches)
    count = close(strict, strict, value_position=True)
    title = official.get("title", official_path)
    strict["title"] = f"{title} (dpspec strict profile)"
    strict["$comment"] = (
        "Generated by tools/build_strict_schemas.py from the vendored official schema"
        f" {official_path}. Do not edit. Objects closed: {count}. Prose patches: "
        + ("; ".join(f"{p['pointer']}: {p['reason']}" for p in patches) or "none")
    )
    strict.pop("$id", None)
    return strict


def render(schema: Json) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the strict schema profiles.")
    parser.add_argument("--write", action="store_true", help="write the generated files")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads((OFFICIAL / "sources.json").read_text(encoding="utf-8"))
        stale = 0
        for entry in manifest["schemas"]:
            official = json.loads((OFFICIAL / entry["path"]).read_text(encoding="utf-8"))
            text = render(build(entry["path"], official))
            target = STRICT / entry["path"]
            current = target.read_text(encoding="utf-8") if target.is_file() else None
            label = f"{entry['standard']} {entry['version']}: {target.relative_to(ROOT)}"
            if current == text:
                print(f"OK       {label}")
            elif args.write:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                print(f"WROTE    {label}")
            else:
                print(f"STALE    {label}")
                stale += 1
    except (OSError, ValueError, KeyError, BuildError) as error:
        print(f"ERROR    {error}", file=sys.stderr)
        return 2
    if stale:
        print("Run: python tools/build_strict_schemas.py --write", file=sys.stderr)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
