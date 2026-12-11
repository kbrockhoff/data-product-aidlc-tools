"""Classify specification changes between a base and a head model (spec FR-040 to FR-044).

Contracts are matched by ID, schema objects and properties by name. Each
change is classified with the FR-040 table:

- breaking: removing or renaming a schema object or property, narrowing a
  type, making an optional property required, removing an allowed value, and
  weakening an SLA on a published output port;
- compatible: everything else.

A breaking change is an error (CMP001) unless the contract's major version is
incremented in the same change, when it is reported as accepted (CMP002).
Business changes to pricing, license, and the offered SLA are reported
separately (CMP010), as are the consumers of changed contracts in the same
repository (CMP020, CMP021).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

from dpspec.findings import Finding, Location, Severity, sort_findings
from dpspec.model.resolve import Contract, Model
from dpspec.model.yamldoc import YamlDocument, escape, pointer
from dpspec.rules.layers import business_details, mappings

Json = Any

PUBLISHED_STATUSES = frozenset({"production", "sunset"})  # FR-044
BUSINESS_SECTIONS = ("pricingPlans", "license", "SLA")  # FR-042
TYPE_WIDENINGS = frozenset({("integer", "number")})
UPPER_BOUNDS = frozenset({"maxLength", "maximum", "exclusiveMaximum", "maxItems", "maxProperties"})
LOWER_BOUNDS = frozenset({"minLength", "minimum", "exclusiveMinimum", "minItems", "minProperties"})
PHYSICAL = re.compile(r"^\s*([A-Za-z_][\w ]*?)\s*(?:\(\s*([\d\s,]+)\s*\))?\s*$")
SEMVER_MAJOR = re.compile(r"^v?(\d+)(?:\.|$)")


class Section:
    """Report sections, in order (spec FR-042, FR-043)."""

    TECHNICAL = "technical"
    BUSINESS = "business"
    CONSUMERS = "consumers"


SECTION_OF = {
    "CMP001": Section.TECHNICAL,
    "CMP002": Section.TECHNICAL,
    "CMP003": Section.TECHNICAL,
    "CMP004": Section.TECHNICAL,
    "CMP005": Section.TECHNICAL,
    "CMP006": Section.TECHNICAL,
    "CMP010": Section.BUSINESS,
    "CMP020": Section.CONSUMERS,
    "CMP021": Section.CONSUMERS,
}


@dataclass(frozen=True)
class Change:
    """One difference in a contract. ``at`` is a pointer into the head document."""

    breaking: bool
    message: str
    at: str


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _number(value: Json) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def major(version: str | None) -> int | None:
    match = SEMVER_MAJOR.match(version or "")
    return int(match.group(1)) if match else None


def major_incremented(base: str | None, head: str | None) -> bool:
    before, after = major(base), major(head)
    return before is not None and after is not None and after > before


# --- schema ------------------------------------------------------------------


def _by_name(items: Json, at: str) -> dict[str, tuple[str, dict[str, Json]]]:
    """Name -> (pointer, element) for a list of named schema elements."""
    found: dict[str, tuple[str, dict[str, Json]]] = {}
    for index, raw in enumerate(_list(items)):
        element = _dict(raw)
        name = element.get("name")
        if isinstance(name, str) and name not in found:
            found[name] = (f"{at}/{index}", element)
    return found


def _physical(value: Json) -> tuple[str, list[int]] | None:
    if not isinstance(value, str):
        return None
    match = PHYSICAL.match(value)
    if match is None:
        return None
    params = [int(p) for p in (match.group(2) or "").replace(" ", "").split(",") if p]
    return match.group(1).lower(), params


def _physical_narrowed(before: Json, after: Json) -> bool:
    if before == after or before is None or after is None:
        return False
    old, new = _physical(before), _physical(after)
    if old is None or new is None or old[0] != new[0] or len(old[1]) != len(new[1]):
        return True
    if old[0] in ("decimal", "numeric") and len(old[1]) == 2:
        # decimal(p, s): integer digits p - s and scale s must both not shrink.
        (p0, s0), (p1, s1) = old[1], new[1]
        return p1 - s1 < p0 - s0 or s1 < s0
    return any(n < o for o, n in zip(old[1], new[1], strict=True))


def _options_narrowed(before: Json, after: Json) -> list[str]:
    old, new = _dict(before), _dict(after)
    reasons: list[str] = []
    for key in sorted(set(old) | set(new)):
        was, now = old.get(key), new.get(key)
        if was == now or now is None:
            continue  # removing an option only widens
        if key in UPPER_BOUNDS or key in LOWER_BOUNDS:
            a, b = _number(was), _number(now)
            tighter = (
                was is None or a is None or b is None or (b < a if key in UPPER_BOUNDS else b > a)
            )
            if tighter:
                reasons.append(f"{key} {was!r} -> {now!r}")
        else:
            reasons.append(f"{key} {was!r} -> {now!r}")
    return reasons


def _enum_values(prop: dict[str, Json]) -> set[str] | None:
    if "enum" not in prop:
        return None
    return {repr(_dict(v).get("value", v)) for v in _list(prop.get("enum"))}


def _renamed(label: str, at: str, before: dict[str, Json], after: dict[str, Json]) -> list[Change]:
    """A changed effective physical name renames what consumers query (FR-040)."""
    old_name = before.get("physicalName") or before.get("name")
    new_name = after.get("physicalName") or after.get("name")
    if old_name == new_name:
        return []
    return [
        Change(True, f"{label}: physical name {old_name!r} -> {new_name!r}", at + "/physicalName")
    ]


def _property_changes(
    name: str, at: str, before: dict[str, Json], after: dict[str, Json]
) -> list[Change]:
    changes: list[Change] = _renamed(name, at, before, after)
    old_type, new_type = before.get("logicalType"), after.get("logicalType")
    if old_type != new_type:
        # Removing a type widens; adding one to an untyped property narrows it.
        widening = (old_type, new_type) in TYPE_WIDENINGS or new_type is None
        changes.append(
            Change(
                not widening,
                f"{name}: logical type {old_type!r} -> {new_type!r}",
                at + "/logicalType",
            )
        )
    if _physical_narrowed(before.get("physicalType"), after.get("physicalType")):
        changes.append(
            Change(
                True,
                f"{name}: physical type {before.get('physicalType')!r} ->"
                f" {after.get('physicalType')!r} is narrower",
                at + "/physicalType",
            )
        )
    for reason in _options_narrowed(
        before.get("logicalTypeOptions"), after.get("logicalTypeOptions")
    ):
        changes.append(
            Change(True, f"{name}: narrower type option {reason}", at + "/logicalTypeOptions")
        )
    if after.get("required") is True and before.get("required") is not True:
        changes.append(Change(True, f"{name}: optional property made required", at + "/required"))
    old_enum, new_enum = _enum_values(before), _enum_values(after)
    if new_enum is not None and old_enum is None:
        changes.append(Change(True, f"{name}: allowed values restricted to an enum", at + "/enum"))
    elif new_enum is not None and old_enum is not None and (removed := old_enum - new_enum):
        values = ", ".join(sorted(removed))
        changes.append(Change(True, f"{name}: allowed values removed: {values}", at + "/enum"))
    # Every other changed field, including judged fields that changed compatibly.
    explained = {c.at.removeprefix(at + "/") for c in changes}
    others = sorted(
        k
        for k in (set(before) | set(after)) - {"properties", "items"} - explained
        if before.get(k) != after.get(k)
    )
    if others:
        changes.append(Change(False, f"{name}: changed {', '.join(others)}", at))
    changes += _properties(name, at, before, after)
    return changes


def _properties(
    parent: str, at: str, before: dict[str, Json], after: dict[str, Json]
) -> list[Change]:
    """Changes to nested properties of an object, and to an array's items."""
    changes: list[Change] = []
    old = _by_name(before.get("properties"), "")
    new = _by_name(after.get("properties"), at + "/properties")
    for name in sorted(set(old) | set(new)):
        label = f"{parent}.{name}"
        if name not in new:
            changes.append(
                Change(True, f"{label}: property removed or renamed", at + "/properties")
            )
        elif name not in old:
            changes.append(Change(False, f"{label}: property added", new[name][0]))
        else:
            changes += _property_changes(label, new[name][0], old[name][1], new[name][1])
    old_items, new_items = before.get("items"), after.get("items")
    if isinstance(old_items, dict) and isinstance(new_items, dict):
        changes += _property_changes(
            f"{parent}[]", at + "/items", _dict(old_items), _dict(new_items)
        )
    elif isinstance(old_items, dict):
        changes.append(Change(True, f"{parent}[]: array items removed", at))
    return changes


def _schema_changes(before: Json, after: Json) -> list[Change]:
    changes: list[Change] = []
    old = _by_name(_dict(before).get("schema"), "")
    new = _by_name(_dict(after).get("schema"), "/schema")
    for name in sorted(set(old) | set(new)):
        if name not in new:
            changes.append(Change(True, f"{name}: schema object removed or renamed", "/schema"))
        elif name not in old:
            changes.append(Change(False, f"{name}: schema object added", new[name][0]))
        else:
            at, after_object = new[name]
            before_object = old[name][1]
            renamed = _renamed(name, at, before_object, after_object)
            changes += renamed
            judged: set[str] = {"properties", "physicalName"} if renamed else {"properties"}
            others = sorted(
                k
                for k in (set(before_object) | set(after_object)) - judged
                if before_object.get(k) != after_object.get(k)
            )
            if others:
                changes.append(Change(False, f"{name}: changed {', '.join(others)}", at))
            changes += _properties(name, at, before_object, after_object)
    return changes


# --- SLA ---------------------------------------------------------------------


def _scale(unit: Json) -> float | None:
    if unit is None:
        return 1.0
    if not isinstance(unit, str):
        return None
    if unit.lower() in ("percent", "%"):
        return 1.0
    return mappings().units.get(unit.lower())


def _sla_key(entry: dict[str, Json]) -> tuple[str, str, str]:
    port = next(
        (
            str(_dict(c).get("value"))
            for c in _list(entry.get("customProperties"))
            if _dict(c).get("property") == "outputPort"
        ),
        "",
    )
    return str(entry.get("property")), str(entry.get("element") or ""), port


def _sla_label(key: tuple[str, str, str]) -> str:
    prop, element, port = key
    return prop + (f" on {element}" if element else "") + (f" for port {port}" if port else "")


def _sla_entries(
    document: Json, at: str
) -> dict[tuple[str, str, str], tuple[str, dict[str, Json]]]:
    found: dict[tuple[str, str, str], tuple[str, dict[str, Json]]] = {}
    for index, raw in enumerate(_list(_dict(document).get("slaProperties"))):
        entry = _dict(raw)
        found.setdefault(_sla_key(entry), (f"{at}/{index}", entry))
    return found


def _sla_changes(before: Json, after: Json) -> tuple[list[Change], list[Change]]:
    """Return (judged changes, changes in an unknown direction)."""
    judged: list[Change] = []
    unknown: list[Change] = []
    old = _sla_entries(before, "")
    new = _sla_entries(after, "/slaProperties")
    directions = mappings().contract_sla
    for key in sorted(set(old) | set(new)):
        label = f"SLA {_sla_label(key)}"
        if key not in new:
            judged.append(Change(True, f"{label}: removed", "/slaProperties"))
            continue
        at, now = new[key]
        if key not in old:
            judged.append(Change(False, f"{label}: added", at))
            continue
        was = old[key][1]
        if was == now:
            continue
        a, b = _number(was.get("value")), _number(now.get("value"))
        sa, sb = _scale(was.get("unit")), _scale(now.get("unit"))
        higher = directions.get(key[0])
        text = (
            f"{label}: {was.get('value')!r} {was.get('unit') or ''}".rstrip()
            + f" -> {now.get('value')!r} {now.get('unit') or ''}".rstrip()
        )
        if a is None or b is None or sa is None or sb is None or higher is None:
            if was.get("value") != now.get("value") or was.get("unit") != now.get("unit"):
                unknown.append(Change(True, text, at + "/value"))
            else:
                judged.append(Change(False, f"{label}: description or schedule changed", at))
            continue
        old_value, new_value = a * sa, b * sb
        if old_value == new_value:
            judged.append(Change(False, f"{label}: changed without changing its value", at))
            continue
        weaker = new_value < old_value if higher else new_value > old_value
        judged.append(Change(weaker, text + (" weakens it" if weaker else ""), at + "/value"))
    return judged, unknown


# --- model level -------------------------------------------------------------


def _odpi_status(model: Model, directory: str) -> str | None:
    product = model.product(directory)
    if product is None or product.files.odpi is None:
        return None
    _, details = business_details(product.files.odpi)  # the same language lint reads
    status = details.get("status")
    return status if isinstance(status, str) else None


def published_contracts(model: Model) -> set[str]:
    """IDs of contracts behind an output port of a published product (FR-044)."""
    found: set[str] = set()
    for product in model.products:
        if _odpi_status(model, product.directory) not in PUBLISHED_STATUSES:
            continue
        for port in product.ports:
            if port.kind == "output" and port.contract_id:
                found.add(port.contract_id)
    return found


def _owned(model: Model) -> dict[str, Contract]:
    return {cid: c for cid, c in model.contracts.items() if c.owner is not None}


def _finding(
    rule: str, severity: Severity, message: str, doc: YamlDocument, at: str, fix: str | None
) -> Finding:
    return Finding(rule, severity, message, doc.location(at), fix)


def _contract_findings(
    contract_id: str, before: Contract, after: Contract, published: bool
) -> list[Finding]:
    doc = after.document
    changes = _schema_changes(before.document.data, after.document.data)
    judged, unknown = _sla_changes(before.document.data, after.document.data)
    if published:
        changes += judged
    else:
        changes += [Change(False, c.message.replace(" weakens it", ""), c.at) for c in judged]
        changes += [Change(False, c.message, c.at) for c in unknown]
        unknown = []
    accepted = major_incremented(before.version, after.version)
    what = f"contract {after.name or contract_id} {before.version} -> {after.version}"
    findings: list[Finding] = []
    for change in changes:
        if not change.breaking:
            findings.append(
                _finding(
                    "CMP003", Severity.INFO, f"compatible: {change.message}", doc, change.at, None
                )
            )
        elif accepted:
            findings.append(
                _finding(
                    "CMP002",
                    Severity.INFO,
                    f"breaking, accepted by the major version increment ({what}): {change.message}",
                    doc,
                    change.at,
                    None,
                )
            )
        else:
            findings.append(
                _finding(
                    "CMP001",
                    Severity.ERROR,
                    f"breaking change without a major version increment ({what}): {change.message}",
                    doc,
                    change.at,
                    f"Increment the major version of the contract (now {after.version}), or"
                    " make the change compatible.",
                )
            )
    for change in unknown:
        findings.append(
            _finding(
                "CMP004",
                Severity.WARNING,
                f"SLA changed on a published port; dpspec cannot tell whether it weakens:"
                f" {change.message}",
                doc,
                change.at,
                "Review the change, or add the property's direction to mappings.yaml contractSla.",
            )
        )
    return findings


def compare_contracts(base: Model, head: Model) -> tuple[list[Finding], set[str]]:
    """Return findings for contract changes and the IDs of changed contracts."""
    findings: list[Finding] = []
    changed: set[str] = set()
    old, new = _owned(base), _owned(head)
    published = published_contracts(base) | published_contracts(head)
    by_path = {c.document.path: c for c in new.values()}
    for contract_id in sorted(set(old) | set(new)):
        if contract_id not in new:
            before = old[contract_id]
            renamed = by_path.get(before.document.path)
            if renamed is not None:
                # Same file, new id: every consumer that names the old id breaks.
                changed.add(contract_id)
                findings.append(
                    _finding(
                        "CMP006",
                        Severity.ERROR,
                        f"contract {before.name or contract_id} changed its id from"
                        f" {contract_id} to {renamed.id}; consumers that name the old id"
                        " lose their input",
                        renamed.document,
                        "/id",
                        "Keep the id. To replace a contract, add a new one and deprecate the"
                        " old one until consumers move.",
                    )
                )
                continue
            if (head.root / before.document.path).exists():
                continue  # the file is there but does not load; lint reports why
            changed.add(contract_id)
            findings.append(
                _finding(
                    "CMP005",
                    Severity.WARNING,
                    f"contract {before.name or contract_id} {before.version} was removed;"
                    " its consumers lose their input",
                    before.document,
                    "",
                    "Keep the contract with status deprecated or retired until consumers move.",
                )
            )
            continue
        if contract_id not in old:
            continue  # a new contract is compatible and has no consumers yet
        result = _contract_findings(
            contract_id, old[contract_id], new[contract_id], contract_id in published
        )
        if result:
            changed.add(contract_id)
        findings += result
    return findings, changed


def _leaf_diffs(before: Json, after: Json, at: str) -> Iterator[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        old, new = cast(dict[str, Json], before), cast(dict[str, Json], after)
        for key in sorted(set(old) | set(new)):
            yield from _leaf_diffs(old.get(key), new.get(key), at + "/" + escape(key))
    elif isinstance(before, list) and isinstance(after, list):
        old_items, new_items = cast(list[Json], before), cast(list[Json], after)
        if len(old_items) != len(new_items):
            yield at
            return
        for index, (was, now) in enumerate(zip(old_items, new_items, strict=True)):
            yield from _leaf_diffs(was, now, f"{at}/{index}")
    elif before != after:
        yield at


def compare_business(base: Model, head: Model) -> list[Finding]:
    """Changes to pricing, license, and the offered SLA (FR-042)."""
    findings: list[Finding] = []
    for product in head.products:
        odpi = product.files.odpi
        previous = base.product(product.directory)
        if odpi is None or previous is None or previous.files.odpi is None:
            continue
        old = _dict(_dict(previous.files.odpi.data).get("product"))
        new = _dict(_dict(odpi.data).get("product"))
        for section in BUSINESS_SECTIONS:
            for at in _leaf_diffs(old.get(section), new.get(section), pointer("product", section)):
                findings.append(
                    _finding(
                        "CMP010",
                        Severity.INFO,
                        f"business change to {section} at {at}",
                        odpi,
                        at,
                        None,
                    )
                )
    return findings


def consumers(head: Model, changed: set[str], base: Model | None = None) -> list[Finding]:
    """Products in this repository whose input ports use a changed contract (FR-043).

    Dependencies come from both models: a consumer of a contract that was
    removed or renamed no longer resolves in the head model.
    """
    findings: list[Finding] = []
    contracts = {**(base.contracts if base else {}), **head.contracts}
    dependencies = set(head.dependencies) | set(base.dependencies if base else [])
    for dependency in sorted(dependencies, key=lambda d: (d.contract_id, d.consumer, d.port)):
        if dependency.contract_id not in changed or dependency.producer == dependency.consumer:
            continue
        product = head.product(dependency.consumer)
        if product is None or product.files.bitol is None:
            continue
        port = next(
            (p for p in product.ports if p.kind == "input" and p.name == dependency.port), None
        )
        contract = contracts.get(dependency.contract_id)
        name = contract.name if contract and contract.name else dependency.contract_id
        findings.append(
            _finding(
                "CMP020",
                Severity.INFO,
                f"product {dependency.consumer} consumes changed contract {name}"
                f" through input port {dependency.port}",
                product.files.bitol,
                port.pointer if port else "",
                None,
            )
        )
    for contract_id in sorted(changed):
        contract = contracts.get(contract_id)
        if contract is None:
            continue
        findings.append(
            Finding(
                "CMP021",
                Severity.INFO,
                f"consumers of contract {contract.name or contract_id} in other repositories"
                " were not checked",
                Location(contract.document.path, "", 1, 1),
                None,
            )
        )
    return findings


def compare(base: Model, head: Model) -> list[Finding]:
    contract_findings, changed = compare_contracts(base, head)
    return sort_findings(
        contract_findings + compare_business(base, head) + consumers(head, changed, base)
    )


__all__ = [
    "SECTION_OF",
    "Section",
    "compare",
    "compare_business",
    "compare_contracts",
    "consumers",
    "major_incremented",
    "published_contracts",
]
