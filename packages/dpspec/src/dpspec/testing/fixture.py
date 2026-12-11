"""Fixture tests: run contract checks on sample files with DuckDB (spec FR-051, research R1).

Fixtures live next to the product, one directory per contract, named after the
contract file, with one CSV or Parquet file per schema object::

    <product>/tests/fixtures/<contract file stem>/<object>.csv

The checks run through datacontract-cli, an optional dependency installed with
``dpspec[test]``. Its results are mapped to TST findings:

- ODCS quality rules, by ``qualityId``: passed (TST010), failed (TST001), failed
  at warning severity (TST007), or not run (TST004, TST005, TST006);
- the checks datacontract-cli derives from the schema itself, such as required,
  enum, unique, primary key, and relationships: failed (TST002);
- checks that could not be evaluated (TST003).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dpspec.findings import Finding, Severity, sort_findings
from dpspec.model.resolve import Contract, Model, Product
from dpspec.testing.prepare import SERVER, Prepared, prepare

Json = Any
FIXTURES_DIR = "tests/fixtures"
FORMATS = (("csv", ".csv"), ("parquet", ".parquet"))


class TestToolMissing(Exception):
    """datacontract-cli is not installed."""


@dataclass(frozen=True)
class Check:
    """One datacontract-cli check result, reduced to what dpspec reports."""

    key: str
    result: str  # passed, failed, warning, error, skipped, or unknown
    quality_id: str | None
    model: str | None
    field: str | None
    name: str
    reason: str


# Runs a prepared contract and returns its checks. Replaced in unit tests.
Runner = Callable[[dict[str, Json]], list[Check]]


def datacontract_runner(contract: dict[str, Json]) -> list[Check]:
    """Run ``contract`` with datacontract-cli against its local fixture server."""
    try:
        from datacontract.data_contract import (  # pyright: ignore[reportMissingImports]
            DataContract,  # pyright: ignore[reportUnknownVariableType]
        )
    except ImportError as error:
        raise TestToolMissing(
            "fixture tests need datacontract-cli; install dpspec[test]"
        ) from error
    runner: Any = DataContract(data_contract_str=json.dumps(contract), server=SERVER)
    run: Any = runner.test()
    checks: list[Check] = []
    for raw in list(run.checks or []):
        item: Any = raw
        result = getattr(item.result, "value", None) or "unknown"
        checks.append(
            Check(
                key=str(item.key or ""),
                result=str(result),
                quality_id=str(item.qualityId) if item.qualityId else None,
                model=str(item.model) if item.model else None,
                field=str(item.field) if item.field else None,
                name=str(item.name or ""),
                reason=str(item.reason or ""),
            )
        )
    return checks


@dataclass(frozen=True)
class FixtureSet:
    contract: Contract
    directory: Path
    data_format: str
    objects: frozenset[str]


def fixture_sets(model: Model, product: Product) -> list[FixtureSet]:
    """Contracts of ``product`` that have fixtures, with the objects that have a file."""
    found: list[FixtureSet] = []
    base = model.root / product.directory / FIXTURES_DIR
    for contract in sorted(product.contracts, key=lambda c: c.document.path):
        stem = Path(contract.document.path).name.removesuffix(".yaml").removesuffix(".odcs")
        directory = base / stem
        if not directory.is_dir():
            continue
        for data_format, suffix in FORMATS:
            names = frozenset(p.stem for p in directory.glob(f"*{suffix}"))
            if names:
                found.append(FixtureSet(contract, directory, data_format, names))
                break
    return found


def _finding(rule: str, severity: Severity, message: str, doc: Any, at: str) -> Finding:
    return Finding(rule, severity, message, doc.location(at), None)


def map_checks(contract: Contract, prepared: Prepared, checks: list[Check]) -> list[Finding]:
    """Turn datacontract-cli checks into findings (pure; unit-tested without the tool)."""
    doc = contract.document
    name = contract.name or contract.id
    findings: list[Finding] = []
    seen: set[str] = set()
    for check in checks:
        if check.quality_id is not None and check.quality_id in prepared.rules:
            at = prepared.rules[check.quality_id]
            seen.add(check.quality_id)
            rule = f"quality rule {check.quality_id} of contract {name}"
            if check.result == "passed":
                findings.append(_finding("TST010", Severity.INFO, f"{rule} passed", doc, at))
            elif check.result == "failed":
                findings.append(
                    _finding("TST001", Severity.ERROR, f"{rule} failed: {check.reason}", doc, at)
                )
            elif check.result == "warning":
                findings.append(
                    _finding("TST007", Severity.WARNING, f"{rule} failed: {check.reason}", doc, at)
                )
            else:
                findings.append(
                    _finding(
                        "TST003",
                        Severity.WARNING,
                        f"{rule} could not be evaluated: {check.reason or check.result}",
                        doc,
                        at,
                    )
                )
            continue
        if check.result == "passed":
            continue
        at = ""
        if check.model is not None:
            at = prepared.properties.get(
                (check.model, check.field or ""), prepared.objects.get(check.model, "")
            )
        subject = f"{check.name} ({check.key})"
        if check.result in ("failed", "warning") and not check.reason.startswith("Error"):
            findings.append(
                _finding(
                    "TST002",
                    Severity.ERROR,
                    f"contract {name}: {subject} failed: {check.reason}",
                    doc,
                    at,
                )
            )
        else:
            findings.append(
                _finding(
                    "TST003",
                    Severity.WARNING,
                    f"contract {name}: {subject} could not be evaluated:"
                    f" {check.reason or check.result}",
                    doc,
                    at,
                )
            )
    for quality_id, at in sorted(prepared.rules.items()):
        if quality_id not in seen:
            findings.append(
                _finding(
                    "TST004",
                    Severity.INFO,
                    f"quality rule {quality_id} of contract {name} was not run:"
                    " datacontract-cli produced no check for it",
                    doc,
                    at,
                )
            )
    for item in prepared.not_run:
        rule_id = "TST005" if item.no_id else "TST006" if item.collision else "TST004"
        severity = Severity.INFO if rule_id == "TST004" else Severity.WARNING
        findings.append(
            _finding(
                rule_id,
                severity,
                f"quality rule {item.rule} of contract {name} was not run: {item.reason}",
                doc,
                item.pointer,
            )
        )
    return findings


def run_fixture_set(fixtures: FixtureSet, runner: Runner) -> list[Finding]:
    contract = fixtures.contract
    suffix = dict(FORMATS)[fixtures.data_format]
    path = str(fixtures.directory.resolve() / f"{{model}}{suffix}")
    prepared = prepare(contract.document.data, set(fixtures.objects), path, fixtures.data_format)
    try:
        checks = runner(prepared.data)
    except TestToolMissing:
        raise
    except Exception as error:  # the engine failed; report, do not crash
        return [
            Finding(
                "TST003",
                Severity.WARNING,
                f"contract {contract.name or contract.id} could not be tested:"
                f" {type(error).__name__}: {error}",
                contract.document.location(""),
                None,
            )
        ]
    return map_checks(contract, prepared, checks)


def run_fixtures(
    model: Model, runner: Runner | None = None, products: set[str] | None = None
) -> tuple[list[Finding], int]:
    """Run the fixture sets of ``products`` (default all). Return findings and contracts run."""
    run = runner or datacontract_runner
    findings: list[Finding] = []
    count = 0
    for product in model.products:
        if products is not None and product.directory not in products:
            continue
        for fixtures in fixture_sets(model, product):
            count += 1
            findings += run_fixture_set(fixtures, run)
    return sort_findings(findings), count


__all__ = [
    "FIXTURES_DIR",
    "Check",
    "FixtureSet",
    "TestToolMissing",
    "datacontract_runner",
    "fixture_sets",
    "map_checks",
    "run_fixture_set",
    "run_fixtures",
]
