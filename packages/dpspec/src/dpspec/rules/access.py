"""ACC rules: access policy references (spec FR-008, FR-024, FR-025).

Fine-grained policies are authztools projects (authorization-sdlc-tools)
stored in the product repository and referenced by their authztools.yaml.
dpspec checks that each referenced file exists (ACC001). Validation and the
role match come from authztools (access_authz: ACC002, ACC010 to ACC012,
ACC100, ACC101, ACC110, ACC120).

When a project has a Lake Formation target, authztools tags and grants the
contract's tables from its entity snapshot (research R4, decision D4), so the
snapshot must classify every contract table and column as the contract does
(ACC020 to ACC022). The contract stays the source of classification.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from dpspec.authz import AuthzError, LakeFormation, load_entities, load_lakeformation, load_project
from dpspec.findings import Finding, Location, Severity
from dpspec.model.resolve import Contract, Model, Product
from dpspec.rules import access_authz
from dpspec.rules.access_authz import AuthzOptions, Reference
from dpspec.translate.helpers import (
    CLASSIFICATIONS,
    Component,
    components,
    owned_contract,
    port_contract_ids,
    schema_objects,
)

Json = Any


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def check(model: Model, authz: AuthzOptions | None = None) -> list[Finding]:
    findings: list[Finding] = []
    root = model.root.resolve()
    references: dict[Path, Reference] = {}
    for product in model.products:
        base = model.root / product.directory
        for doc in product.files.components:
            data = _dict(doc.data)
            if data.get("type") != "accessPolicy":
                continue
            for index, raw in enumerate(_list(_dict(data.get("spec")).get("policies"))):
                path = _dict(raw).get("path")
                if not isinstance(path, str):
                    continue
                at = f"/spec/policies/{index}/path"
                target = (base / path).resolve()
                if not target.is_relative_to(root) or not target.is_file():
                    findings.append(
                        Finding(
                            "ACC001",
                            Severity.ERROR,
                            f"access policy file {path!r} does not exist in the product repository",
                            doc.location(at),
                            "Add the policy definition or correct the path, relative to the"
                            " product directory.",
                        )
                    )
                    continue
                reference = references.setdefault(
                    target,
                    Reference(target, target.relative_to(root).as_posix(), doc.location(at)),
                )
                component = _component(product, doc)
                if component is not None:
                    for contract in _contracts(product, component):
                        roles = _dict(contract.document.data).get("roles")
                        where = contract.document.location("/roles" if roles else "")
                        if all(c.id != contract.id for c, _ in reference.contracts):
                            reference.contracts.append((contract, where))
                findings += _snapshot(model, product, doc, at, target)
    findings += access_authz.check(
        model.root, list(references.values()), authz or AuthzOptions.off()
    )
    return findings


Entities = dict[tuple[str, str], dict[str, Json]]


def _component(product: Product, doc: Any) -> Component | None:
    data = _dict(doc.data)
    return next((c for c in components(product, "accessPolicy") if c.id == data.get("id")), None)


def _contracts(product: Product, component: Component) -> list[Contract]:
    ids: set[str] = set()
    for target in component.applies_to:
        if isinstance(target.get("contractId"), str):
            ids.add(str(target["contractId"]))
        if isinstance(target.get("port"), str):
            ids |= port_contract_ids(product, {str(target["port"])})
    found = (owned_contract(product, i) for i in sorted(ids))
    return [c for c in found if c is not None]


def _snapshot(model: Model, product: Product, doc: Any, at: str, config: Path) -> list[Finding]:
    """ACC020-ACC022: the Lake Formation snapshot of one authztools project."""
    component = _component(product, doc)
    if component is None:
        return []
    root = model.root.resolve()
    shown = config.relative_to(root).as_posix()
    try:
        project = load_project(config)
        target = project.lakeformation()
        if target is None:
            return []  # dpspec writes the LF-tags itself
        lakeformation = load_lakeformation(target)
        entities = load_entities(project)
    except AuthzError as error:
        return [
            Finding(
                "ACC020",
                Severity.ERROR,
                f"access policy {shown} cannot be checked against the contract: {error}",
                doc.location(at),
                "Fix the authztools project; authztools config --config <file> checks it.",
            )
        ]
    findings: list[Finding] = []
    for contract in _contracts(product, component):
        findings += _contract(contract, component, lakeformation, entities, shown)
    return findings


def _contract(
    contract: Contract,
    component: Component,
    lakeformation: LakeFormation,
    entities: Entities,
    shown: str,
) -> list[Finding]:
    findings: list[Finding] = []
    column_tag = lakeformation.rank_tag("column")
    table_tag = lakeformation.rank_tag("table")
    for obj in schema_objects(contract):
        if not obj.is_table():
            continue
        physical = obj.data.get("physicalName")
        name = physical if isinstance(physical, str) and physical else obj.name
        tables = sorted(
            eid
            for etype, eid in entities
            if etype == lakeformation.table_type and (eid == name or eid.endswith("." + name))
        )
        if not tables:
            findings.append(
                _missing(f"table {name}", lakeformation.table_type, shown, obj.location())
            )
            continue
        for table in tables:
            # classification names, resolved through the table tag below: the column
            # and table tags may rank the same names on different scales
            classes: list[str] = []
            for pointer, prop in obj.properties():
                column = prop.get("name")
                if not isinstance(column, str):
                    continue
                key = (lakeformation.column_type, f"{table}.{column}")
                where = contract.document.location(pointer)
                if key not in entities:
                    findings.append(
                        _missing(
                            f"column {table}.{column}", lakeformation.column_type, shown, where
                        )
                    )
                    continue
                if column_tag is None:
                    continue
                name = _classification(prop.get("classification"), column_tag.values)
                expected = column_tag.rank(name)
                if expected is None:
                    findings.append(
                        _unmapped(prop.get("classification"), column_tag.key, shown, where)
                    )
                    continue
                classes.append(name)
                findings += _compare(
                    entities[key],
                    column_tag.attribute,
                    expected,
                    column_tag.values,
                    f"column {table}.{column}",
                    shown,
                    where,
                )
            if table_tag is None:
                continue
            ranks: list[int] = []
            unmapped = False
            for name in dict.fromkeys(classes):
                rank = table_tag.rank(name)
                if rank is None:
                    findings.append(_unmapped(name, table_tag.key, shown, obj.location()))
                    unmapped = True
                else:
                    ranks.append(rank)
            sensitivity = component.spec.get("sensitivity")
            if isinstance(sensitivity, str):
                rank = table_tag.rank(sensitivity)
                if rank is None:
                    where = component.location("/spec/sensitivity")
                    findings.append(_unmapped(sensitivity, table_tag.key, shown, where))
                    unmapped = True
                else:
                    ranks.append(rank)
            if unmapped:
                continue
            expected = max(ranks) if ranks else max(table_tag.values.values())
            findings += _compare(
                entities[(lakeformation.table_type, table)],
                table_tag.attribute,
                expected,
                table_tag.values,
                f"table {table}",
                shown,
                obj.location(),
            )
    return findings


def _classification(classification: Json, values: dict[str, int]) -> str:
    """An ODCS classification; the tag's highest-ranked value when it is missing (FR-066)."""
    if not isinstance(classification, str):
        return max(values, key=lambda n: values[n])
    return classification


def _missing(what: str, etype: str, shown: str, where: Location) -> Finding:
    return Finding(
        "ACC021",
        Severity.ERROR,
        f"contract {what} has no {etype} entity in the snapshot of access policy {shown}",
        where,
        "Add it to the policy's entities.json; authztools neither tags nor grants it.",
    )


def _unmapped(classification: Json, key: str, shown: str, where: Location) -> Finding:
    known = ", ".join(c for c in CLASSIFICATIONS)
    return Finding(
        "ACC022",
        Severity.ERROR,
        f"classification {classification!r} has no value in LF-Tag {key} of access policy {shown}",
        where,
        f"Add it to the tag's values in the Lake Formation target config (ODCS uses {known}).",
    )


def _compare(
    attrs: dict[str, Json],
    attribute: str,
    expected: int,
    values: dict[str, int],
    what: str,
    shown: str,
    where: Location,
) -> list[Finding]:
    actual = attrs.get(attribute)
    if actual == expected and not isinstance(actual, bool):
        return []
    names = {r: n for n, r in values.items()}
    shown_actual = names.get(actual, repr(actual)) if isinstance(actual, int) else repr(actual)
    return [
        Finding(
            "ACC022",
            Severity.ERROR,
            f"{what} is {shown_actual} in the snapshot of access policy {shown}, but the"
            f" contract makes it {names[expected]}",
            where,
            f"Set {attribute} to {expected} in the policy's entities.json; the contract is the"
            " source of classification.",
        )
    ]
