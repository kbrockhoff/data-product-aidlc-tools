"""Compatibility diff (spec user story 3, FR-040 to FR-044)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from dpspec.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, app
from dpspec.diff.compare import major_incremented
from dpspec.diff.run import diff
from typer.testing import CliRunner

from .conftest import EXAMPLES, git

CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
LAPSED = "          - value: lapsed\n            description: No order in the last 12 months\n"
BRIEFING = "ai-ready/contracts/customer-support-briefing.odcs.yaml"
runner = CliRunner()


@pytest.fixture
def specs(tmp_path: Path) -> Path:
    """The examples committed in a repository, with the commit tagged ``base``."""
    work = tmp_path / "repo"
    shutil.copytree(EXAMPLES, work)
    (work / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "base", cwd=work)
    git("tag", "base", cwd=work)
    return work


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def bump(specs: Path, path: str = CONTRACT, old: str = "3.0.0", new: str = "4.0.0") -> None:
    edit(specs / path, f"\nversion: {old}\n", f"\nversion: {new}\n")


def technical(specs: Path) -> list[tuple[str, str]]:
    return [
        (f.rule_id, f.message)
        for f in diff(specs, "base").findings
        if f.rule_id in ("CMP001", "CMP002", "CMP003", "CMP004", "CMP005")
    ]


def rules(specs: Path) -> list[str]:
    return [rule for rule, _ in technical(specs)]


# Each FR-040 breaking kind: (file, old text, new text, message fragment).
BREAKING = {
    "remove column": (
        CONTRACT,
        "      - name: customer_type\n",
        "      - name: customer_kind\n",
        "customers.customer_type: property removed or renamed",
    ),
    "narrow logical type": (
        CONTRACT,
        "        name: customer_id\n        logicalType: string\n",
        "        name: customer_id\n        logicalType: integer\n",
        "logical type 'string' -> 'integer'",
    ),
    "optional to required": (
        CONTRACT,
        "      - name: segment\n        logicalType: string\n",
        "      - name: segment\n        logicalType: string\n        required: true\n",
        "customers.segment: optional property made required",
    ),
    "remove allowed value": (
        CONTRACT,
        "          - value: lapsed\n",
        "          - value: dormant\n",
        "customers.segment: allowed values removed: 'lapsed'",
    ),
    "weaken published SLA": (
        CONTRACT,
        "    value: 99.9\n    unit: percent\n",
        "    value: 99.5\n    unit: percent\n",
        "SLA availability: 99.9 percent -> 99.5 percent weakens it",
    ),
}


@pytest.mark.parametrize("kind", sorted(BREAKING))
def test_breaking_without_major_increment_is_an_error(specs: Path, kind: str) -> None:
    path, old, new, fragment = BREAKING[kind]
    edit(specs / path, old, new)
    findings = technical(specs)
    assert any(rule == "CMP001" and fragment in message for rule, message in findings), findings
    result = diff(specs, "base")
    assert result.failed()


@pytest.mark.parametrize("kind", sorted(BREAKING))
def test_breaking_with_major_increment_is_accepted(specs: Path, kind: str) -> None:
    path, old, new, fragment = BREAKING[kind]
    edit(specs / path, old, new)
    bump(specs)
    findings = technical(specs)
    assert "CMP001" not in {rule for rule, _ in findings}
    assert any(rule == "CMP002" and fragment in message for rule, message in findings), findings
    assert not diff(specs, "base").failed()


@pytest.mark.parametrize(
    ("old", "new", "fragment"),
    [
        (  # add a column
            "      - name: segment\n",
            "      - name: tier\n        logicalType: string\n        classification: internal\n"
            "      - name: segment\n",
            "customers.tier: property added",
        ),
        (  # add an allowed value
            "          - value: lapsed\n",
            "          - value: lapsed\n          - value: dormant\n",
            "customers.segment: changed",
        ),
        (  # strengthen the SLA
            "    value: 99.9\n    unit: percent\n",
            "    value: 99.95\n    unit: percent\n",
            "SLA availability: 99.9 percent -> 99.95 percent",
        ),
        (  # same SLA in another unit
            "    value: 4\n    unit: hour\n",
            "    value: 240\n    unit: minute\n",
            "SLA timeToRepair: changed without changing its value",
        ),
        (  # description only
            "    description: One merged record for each customer\n",
            "    description: One merged record per customer\n",
            "customers: changed description",
        ),
    ],
)
def test_compatible_changes(specs: Path, old: str, new: str, fragment: str) -> None:
    edit(specs / CONTRACT, old, new)
    findings = technical(specs)
    assert findings and all(rule == "CMP003" for rule, _ in findings), findings
    assert any(fragment in message for _, message in findings), findings
    assert not diff(specs, "base").failed()


def test_widening_integer_to_number_is_compatible(specs: Path) -> None:
    path = specs / CONTRACT
    edit(
        path,
        "        name: customer_id\n        logicalType: string\n",
        "        name: customer_id\n        logicalType: integer\n",
    )
    git("commit", "-q", "-am", "integer", cwd=specs)
    git("tag", "-f", "base", cwd=specs)
    edit(
        path,
        "        name: customer_id\n        logicalType: integer\n",
        "        name: customer_id\n        logicalType: number\n",
    )
    assert rules(specs) == ["CMP003"]


def test_sla_weakening_on_unpublished_port_is_compatible(specs: Path) -> None:
    edit(
        specs / BRIEFING,
        "    value: 99.5\n    unit: percent\n",
        "    value: 99.0\n    unit: percent\n",
    )
    assert rules(specs) == ["CMP003"]


def test_sla_in_unknown_direction_is_a_warning(specs: Path) -> None:
    edit(specs / CONTRACT, "    value: 4\n    unit: hour\n", "    value: 4\n    unit: fortnight\n")
    assert rules(specs) == ["CMP004"]
    assert not diff(specs, "base").failed()


def test_removed_sla_on_published_port_is_breaking(specs: Path) -> None:
    edit(specs / CONTRACT, "  - property: timeToRepair\n    value: 4\n    unit: hour\n", "")
    assert rules(specs) == ["CMP001"]


def test_removed_contract_is_a_warning(specs: Path) -> None:
    (specs / BRIEFING).unlink()
    assert "CMP005" in rules(specs)


def test_no_changes_no_findings(specs: Path) -> None:
    result = diff(specs, "base")
    assert result.findings == [] and result.changed == []


def test_price_change_is_a_business_change(specs: Path) -> None:
    edit(specs / "external/product.odpi.yaml", "          price: 0\n", "          price: 5\n")
    result = diff(specs, "base")
    assert [f.rule_id for f in result.findings] == ["CMP010"]
    assert result.findings[0].location is not None
    assert result.findings[0].location.pointer.endswith("/price")
    assert not result.failed()


def test_consumers_in_the_repository_are_listed(specs: Path) -> None:
    edit(specs / CONTRACT, LAPSED, "")
    findings = diff(specs, "base").findings
    consumers = sorted(
        f.location.file for f in findings if f.rule_id == "CMP020" and f.location is not None
    )
    assert consumers == [
        "ai-ready/product.bitol.yaml",
        "analytical/product.bitol.yaml",
        "machine-learning/product.bitol.yaml",
    ]
    assert [f.rule_id for f in findings].count("CMP021") == 1


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("3.0.0", "4.0.0", True),
        ("3.0.0", "3.1.0", False),
        ("v1.2.0", "v2.0.0", True),
        ("3.0.0", "2.0.0", False),
        (None, "1.0.0", False),
        ("x", "1.0.0", False),
    ],
)
def test_major_incremented(before: str | None, after: str, expected: bool) -> None:
    assert major_incremented(before, after) is expected


def test_cli_text_has_sections_and_exit_codes(specs: Path) -> None:
    clean = runner.invoke(app, ["diff", str(specs), "--base", "base"])
    assert clean.exit_code == EXIT_OK, clean.output
    edit(specs / CONTRACT, LAPSED, "")
    edit(specs / "external/product.odpi.yaml", "          price: 0\n", "          price: 5\n")
    result = runner.invoke(app, ["diff", str(specs), "--base", "base"])
    assert result.exit_code == EXIT_FINDINGS, result.output
    out = result.stdout
    positions = [out.index(t) for t in ("== Technical", "== Business", "== Affected")]
    assert positions == sorted(positions)
    assert "2 specification file(s) changed" in out
    assert "other repositories were not checked" in out


def test_cli_json(specs: Path) -> None:
    edit(specs / CONTRACT, LAPSED, "")
    bump(specs)
    result = runner.invoke(app, ["diff", str(specs), "--base", "base", "-f", "json"])
    assert result.exit_code == EXIT_OK, result.output
    document = json.loads(result.stdout)
    assert document["command"] == "diff"
    assert "CMP002" in {f["ruleId"] for f in document["findings"]}


def test_cli_unknown_ref_exits_2(specs: Path) -> None:
    result = runner.invoke(app, ["diff", str(specs), "--base", "nope"])
    assert result.exit_code == EXIT_ERROR


def test_unparseable_contract_is_not_reported_as_removed(specs: Path) -> None:
    (specs / CONTRACT).write_text("id: [\n", encoding="utf-8")
    assert "CMP005" not in rules(specs)
