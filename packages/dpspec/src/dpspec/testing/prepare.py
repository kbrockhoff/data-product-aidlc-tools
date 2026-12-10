"""Prepare a contract for datacontract-cli and remember what each check means (research R1).

datacontract-cli reports each quality rule's result with the rule's ``id`` as
``qualityId``. Rules whose results cannot be mapped back are removed from the
copy that is run and reported as not run:

- ``text`` rules, which no engine can run;
- ``custom`` rules for another engine;
- rules without an ``id``;
- library rules that share a check key with another rule on the same object
  or property and metric (datacontract-cli#1876). A collision breaks every
  check on the object, not just the two rules, so both are removed;
- rules on nested properties.

The contract's ``servers`` are replaced by one local server for the fixtures.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, cast

Json = Any
SERVER = "dpspec-fixtures"


@dataclass(frozen=True)
class NotRun:
    rule: str  # rule id, or a label when it has none
    pointer: str
    reason: str
    no_id: bool = False
    collision: bool = False


@dataclass
class Prepared:
    data: dict[str, Json]  # the contract to run
    rules: dict[str, str] = field(default_factory=dict[str, str])  # quality id -> pointer
    not_run: list[NotRun] = field(default_factory=list[NotRun])
    objects: dict[str, str] = field(default_factory=dict[str, str])  # name -> pointer
    properties: dict[tuple[str, str], str] = field(default_factory=dict[tuple[str, str], str])


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _rules(
    node: dict[str, Json], at: str, owner: str, prepared: Prepared, nested: bool
) -> list[Json]:
    """Return the rules of ``node`` that will run, recording the others."""
    candidates: list[tuple[str, dict[str, Json]]] = []
    for index, raw in enumerate(_list(node.get("quality"))):
        rule = _dict(raw)
        pointer = f"{at}/quality/{index}"
        rule_id = rule.get("id")
        label = str(rule_id) if isinstance(rule_id, str) else f"{owner} quality rule {index}"
        kind = rule.get("type", "library")
        reason = ""
        if nested:
            reason = "rules on nested properties are not run"
        elif kind == "text":
            reason = "text rules are for people"
        elif kind == "custom" and rule.get("engine") != "datacontract-cli":
            reason = f"custom rules for engine {rule.get('engine')!r} are not run"
        elif kind not in ("library", "sql", "custom"):
            reason = f"rule type {kind!r} is not run"
        elif not isinstance(rule_id, str):
            prepared.not_run.append(
                NotRun(
                    label,
                    pointer,
                    "the rule has no id, so its result cannot be reported",
                    no_id=True,
                )
            )
            continue
        if reason:
            prepared.not_run.append(NotRun(label, pointer, reason))
            continue
        candidates.append((pointer, rule))
    keys: dict[str, int] = {}
    for _, rule in candidates:
        if rule.get("type", "library") == "library":
            metric = str(rule.get("metric"))
            keys[metric] = keys.get(metric, 0) + 1
    kept: list[Json] = []
    for pointer, rule in candidates:
        metric = str(rule.get("metric"))
        if rule.get("type", "library") == "library" and keys[metric] > 1:
            prepared.not_run.append(
                NotRun(
                    str(rule["id"]),
                    pointer,
                    f"several {metric} rules on {owner} share one check key"
                    " (datacontract-cli#1876)",
                    collision=True,
                )
            )
            continue
        prepared.rules[str(rule["id"])] = pointer
        kept.append(rule)
    return kept


def _properties(
    obj: dict[str, Json], at: str, object_name: str, prepared: Prepared, depth: int
) -> None:
    for index, raw in enumerate(_list(obj.get("properties"))):
        prop = _dict(raw)
        pointer = f"{at}/properties/{index}"
        name = prop.get("name")
        if depth == 0 and isinstance(name, str):
            prepared.properties[(object_name, name)] = pointer
        label = f"{object_name}.{name}"
        prop["quality"] = _rules(prop, pointer, label, prepared, nested=depth > 0)
        if not prop["quality"]:
            del prop["quality"]
        _properties(prop, pointer, object_name, prepared, depth + 1)
        items = prop.get("items")
        if isinstance(items, dict):
            _properties(_dict(items), pointer + "/items", object_name, prepared, depth + 1)


def prepare(data: dict[str, Json], objects: set[str], path: str, data_format: str) -> Prepared:
    """A copy of contract ``data`` limited to ``objects``, with a local fixture server.

    ``path`` is a template with ``{model}`` for the schema object name.
    """
    copied = copy.deepcopy(data)
    prepared = Prepared(copied)
    kept: list[Json] = []
    for index, raw in enumerate(_list(copied.get("schema"))):
        obj = _dict(raw)
        name = obj.get("name")
        if not isinstance(name, str) or name not in objects:
            continue
        at = f"/schema/{index}"
        prepared.objects[name] = at
        obj["quality"] = _rules(obj, at, name, prepared, nested=False)
        if not obj["quality"]:
            del obj["quality"]
        _properties(obj, at, name, prepared, 0)
        kept.append(obj)
    copied["schema"] = kept
    copied["servers"] = [{"server": SERVER, "type": "local", "path": path, "format": data_format}]
    return prepared


__all__ = ["SERVER", "NotRun", "Prepared", "prepare"]
