"""POL rules: built-in organization policy (spec FR-019)."""

from __future__ import annotations

from typing import Any, cast

from dpspec.findings import Finding, Severity
from dpspec.model.resolve import Model
from dpspec.model.yamldoc import YamlDocument

Json = Any


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _owner(doc: YamlDocument) -> list[Finding]:
    team = _dict(_dict(doc.data).get("team"))
    members = [_dict(m) for m in _list(team.get("members"))]
    if any(m.get("role") == "owner" for m in members):
        return []
    return [
        Finding(
            "POL001",
            Severity.ERROR,
            "the product team has no member with role owner",
            doc.location("/team" if team else ""),
            "Add a team member with role: owner.",
        )
    ]


def _output_contracts(doc: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    for index, raw in enumerate(_list(_dict(doc.data).get("outputPorts"))):
        port = _dict(raw)
        if not port.get("contractId"):
            findings.append(
                Finding(
                    "POL002",
                    Severity.ERROR,
                    f"output port {port.get('name', index)!r} has no contractId",
                    doc.location(f"/outputPorts/{index}"),
                    "Add a contract under contracts/ and set contractId to its id.",
                )
            )
    return findings


def _classification(doc: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []

    def walk(properties: Json, at: str) -> None:
        for index, raw in enumerate(_list(properties)):
            prop = _dict(raw)
            here = f"{at}/{index}"
            if not prop.get("classification"):
                findings.append(
                    Finding(
                        "POL003",
                        Severity.ERROR,
                        f"property {prop.get('name', index)!r} has no classification",
                        doc.location(here),
                        "Add classification, for example public, internal, confidential,"
                        " or restricted.",
                    )
                )
            walk(prop.get("properties"), here + "/properties")
            items = _dict(prop.get("items"))
            walk(items.get("properties"), here + "/items/properties")

    for index, raw in enumerate(_list(_dict(doc.data).get("schema"))):
        walk(_dict(raw).get("properties"), f"/schema/{index}/properties")
    return findings


def check(model: Model) -> list[Finding]:
    findings: list[Finding] = []
    for product in model.products:
        if product.files.bitol is not None:
            findings += _owner(product.files.bitol)
            findings += _output_contracts(product.files.bitol)
        for contract in product.files.contracts:
            findings += _classification(contract)
    return findings
