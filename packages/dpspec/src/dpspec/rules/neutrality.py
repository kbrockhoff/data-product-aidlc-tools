"""NEU rules: platform-specific values outside a binding (spec FR-020)."""

from __future__ import annotations

import re
from typing import Any, cast

from dpspec.findings import Finding, Severity
from dpspec.model.loader import ProductFiles
from dpspec.model.yamldoc import YamlDocument, escape

Json = Any

PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("NEU001", re.compile(r"\barn:aws[a-z-]*:[a-z0-9-]+:"), "an AWS ARN"),
    ("NEU002", re.compile(r"^\d{12}$"), "what looks like an AWS account id"),
    (
        "NEU003",
        re.compile(
            r"\b(?:us|eu|ap|sa|ca|me|af|il|mx)-(?:gov-)?"
            r"(?:north|south|east|west|central|northeast|northwest|southeast|southwest)-\d\b"
        ),
        "an AWS region",
    ),
    (
        "NEU004",
        re.compile(
            r"\b[\w.-]+\.(?:amazonaws\.com|snowflakecomputing\.com|cloud\.databricks\.com"
            r"|azuredatabricks\.net|database\.windows\.net|googleapis\.com)\b",
            re.IGNORECASE,
        ),
        "a platform hostname",
    ),
)


def _strings(node: Json, at: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(node, str):
        found.append((at, node))
    elif isinstance(node, dict):
        for key, value in cast(dict[str, Json], node).items():
            found += _strings(value, at + "/" + escape(key))
    elif isinstance(node, list):
        for index, value in enumerate(cast(list[Json], node)):
            found += _strings(value, f"{at}/{index}")
    return found


def check_document(doc: YamlDocument, *, contract: bool) -> list[Finding]:
    findings: list[Finding] = []
    for at, value in _strings(doc.data, ""):
        for rule_id, pattern, what in PATTERNS:
            if pattern.search(value):
                findings.append(
                    Finding(
                        rule_id,
                        Severity.ERROR,
                        f"value contains {what}; platform values belong in a binding",
                        doc.location(at),
                        "Move the value to a file under bindings/ and refer to it there.",
                    )
                )
    data: Json = doc.data
    if contract and isinstance(data, dict) and "servers" in data:
        findings.append(
            Finding(
                "NEU005",
                Severity.ERROR,
                "contract declares servers; translators supply servers from the binding",
                doc.location("/servers"),
                "Remove servers and put the platform details in a binding.",
            )
        )
    return findings


def check(products: list[ProductFiles]) -> list[Finding]:
    findings: list[Finding] = []
    for product in products:
        for doc in (product.odpi, product.bitol):
            if doc is not None:
                findings += check_document(doc, contract=False)
        for doc in product.contracts:
            findings += check_document(doc, contract=True)
        for doc in product.components:
            findings += check_document(doc, contract=False)
    return findings
