"""Fixture tests (spec user story 5, FR-050, FR-051; research R1)."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import Any

import pytest
from dpspec.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, app
from dpspec.model.resolve import load_model
from dpspec.testing.fixture import Check, fixture_sets, map_checks
from dpspec.testing.prepare import SERVER, prepare
from dpspec.testing.run import Level, run_tests
from typer.testing import CliRunner

from .conftest import EXAMPLES

FIXTURES = "master-data/tests/fixtures/customer-360"
CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    (target / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    return target


def rewrite(path: Path, column: str, change: Any) -> None:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    index = rows[0].index(column)
    for number, row in enumerate(rows[1:], start=1):
        row[index] = change(number, row[index])
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# --- prepare (pure) ------------------------------------------------------------

CONTRACT_DATA: dict[str, Any] = {
    "id": "c",
    "servers": [{"server": "prod", "type": "s3"}],
    "schema": [
        {
            "name": "a",
            "quality": [
                {"id": "rows", "type": "library", "metric": "rowCount", "mustBeGreaterThan": 0},
                {"type": "library", "metric": "rowCount", "mustBeLessThan": 9},
                {"id": "story", "type": "text", "description": "x"},
                {"id": "gx", "type": "custom", "engine": "greatExpectations"},
            ],
            "properties": [
                {
                    "name": "x",
                    "quality": [
                        {"id": "n1", "type": "library", "metric": "nullValues", "mustBe": 0},
                        {"id": "n2", "type": "library", "metric": "nullValues", "mustBe": 0},
                        {"id": "d", "type": "library", "metric": "duplicateValues", "mustBe": 0},
                    ],
                },
                {
                    "name": "nested",
                    "properties": [
                        {"name": "y", "quality": [{"id": "deep", "metric": "nullValues"}]}
                    ],
                },
            ],
        },
        {"name": "b"},
    ],
}


def test_prepare_keeps_only_mappable_rules() -> None:
    prepared = prepare(CONTRACT_DATA, {"a"}, "/f/{model}.csv", "csv")
    assert [o["name"] for o in prepared.data["schema"]] == ["a"]
    assert prepared.data["servers"] == [
        {"server": SERVER, "type": "local", "path": "/f/{model}.csv", "format": "csv"}
    ]
    assert prepared.rules == {
        "rows": "/schema/0/quality/0",
        "d": "/schema/0/properties/0/quality/2",
    }
    reasons = {n.rule: n for n in prepared.not_run}
    assert reasons["a quality rule 1"].no_id
    assert "text rules" in reasons["story"].reason
    assert "greatExpectations" in reasons["gx"].reason
    assert reasons["n1"].collision and reasons["n2"].collision
    assert "nested" in reasons["deep"].reason
    assert prepared.properties[("a", "x")] == "/schema/0/properties/0"
    assert CONTRACT_DATA["servers"] == [{"server": "prod", "type": "s3"}]  # input untouched


def test_map_checks() -> None:
    model, _ = load_model(EXAMPLES)
    contract = model.contracts["5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"]
    prepared = prepare(contract.document.data, {"customers"}, "/f/{model}.csv", "csv")
    checks = [
        Check("k1", "failed", "segment_present", "customers", "segment", "n", "was 50%"),
        Check("k2", "warning", "customer_id_unique", "customers", "customer_id", "n", "was 1"),
        Check("k3", "failed", None, "customers", "customer_type", "enum", "bad value"),
        Check("k4", "failed", None, "customers", "segment", "req", "Error evaluating check: x"),
        Check("k5", "passed", None, "customers", "segment", "ok", ""),
    ]
    found = {(f.rule_id, f.location.pointer if f.location else "") for f in map_checks(
        contract, prepared, checks
    )}  # fmt: skip
    assert ("TST001", prepared.rules["segment_present"]) in found
    assert ("TST007", prepared.rules["customer_id_unique"]) in found
    assert ("TST002", prepared.properties[("customers", "customer_type")]) in found
    assert ("TST003", prepared.properties[("customers", "segment")]) in found
    assert ("TST004", prepared.rules["billing_region_present"]) in found  # no check produced
    assert sum(1 for rule, _ in found if rule == "TST004") == 3  # plus the two text rules


# --- fixtures through datacontract-cli ----------------------------------------


def test_fixture_sets_find_contract_directories() -> None:
    model, _ = load_model(EXAMPLES)
    product = model.product("master-data")
    assert product is not None
    sets = fixture_sets(model, product)
    assert [(s.contract.document.path, s.data_format, sorted(s.objects)) for s in sets] == [
        (CONTRACT, "csv", ["customer_consents", "customer_source_ids", "customers"])
    ]


def test_examples_pass(repo: Path) -> None:
    result = run_tests(repo, Level.FIXTURE)
    assert result.ran == 1 and not result.failed()
    assert {f.rule_id for f in result.findings} == {"TST010", "TST004"}


def test_failing_quality_rule_names_rule_and_contract(repo: Path) -> None:
    rewrite(repo / FIXTURES / "customers.csv", "segment", lambda n, v: "")
    result = run_tests(repo, Level.FIXTURE)
    failures = [f for f in result.findings if f.rule_id == "TST001"]
    assert len(failures) == 1 and result.failed()
    finding = failures[0]
    assert "segment_present" in finding.message and "Customer 360" in finding.message
    assert finding.location is not None and finding.location.file == CONTRACT
    assert finding.location.line


def test_schema_violation_is_tst002(repo: Path) -> None:
    rewrite(repo / FIXTURES / "customers.csv", "customer_type", lambda n, v: "robot")
    result = run_tests(repo, Level.FIXTURE)
    assert any(f.rule_id == "TST002" and "customer_type" in f.message for f in result.findings)


def test_colliding_rules_are_not_run_and_do_not_break_others(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "          - id: customer_id_unique\n",
        "          - id: customer_id_unique_again\n            type: library\n"
        "            metric: duplicateValues\n            mustBeLessThan: 1\n"
        "          - id: customer_id_unique\n",
    )
    result = run_tests(repo, Level.FIXTURE)
    collided = sorted(f.message.split()[2] for f in result.findings if f.rule_id == "TST006")
    assert collided == ["customer_id_unique", "customer_id_unique_again"]
    assert "TST003" not in {f.rule_id for f in result.findings}
    passed = {f.message.split()[2] for f in result.findings if f.rule_id == "TST010"}
    assert passed == {"segment_present", "billing_region_present"}


def test_cli_fixture_level(repo: Path) -> None:
    ok = runner.invoke(app, ["test", str(repo)])
    assert ok.exit_code == EXIT_OK, ok.output
    assert "Tested 1 item(s) at the fixture level." in ok.stdout
    rewrite(repo / FIXTURES / "customers.csv", "segment", lambda n, v: "")
    bad = runner.invoke(app, ["test", str(repo), "--format", "json"])
    assert bad.exit_code == EXIT_FINDINGS
    assert '"ruleId": "TST001"' in bad.stdout and '"command": "test --level fixture"' in bad.stdout


def test_cli_translation_level(repo: Path) -> None:
    result = runner.invoke(app, ["test", str(repo), "--level", "translation"])
    assert result.exit_code == EXIT_OK, result.output


def test_cli_unknown_and_live_levels_exit_2(repo: Path) -> None:
    assert runner.invoke(app, ["test", str(repo), "--level", "smoke"]).exit_code == EXIT_ERROR
    assert runner.invoke(app, ["test", str(repo), "--level", "live"]).exit_code == EXIT_ERROR


def test_lint_errors_stop_the_run(repo: Path) -> None:
    edit(repo / "master-data/product.bitol.yaml", "role: owner", "role: steward")
    result = run_tests(repo, Level.FIXTURE)
    assert {f.rule_id for f in result.findings} == {"POL001"} and result.ran == 0
