"""Lint rules, configuration, suppressions, and the failure threshold."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from dpspec.findings import Severity
from dpspec.lint import LintResult
from dpspec.lint import lint as run_lint
from dpspec.rules import registry

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
NET_REVENUE = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a04"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def lint(root: Path) -> LintResult:
    """Lint, leaving out ACC100.

    The examples reference an access policy that cannot be validated until
    authorization-sdlc-tools exists, so ACC100 is always reported. These tests
    are about other rules; test_examples_lint_clean checks ACC100 itself.
    """
    result = run_lint(root)
    result.findings = [f for f in result.findings if f.rule_id != "ACC100"]
    return result


def ids(result: LintResult) -> list[str]:
    return sorted({f.rule_id for f in result.findings})


def test_examples_lint_clean() -> None:
    result = run_lint(EXAMPLES)
    assert [f.rule_id for f in result.findings] == ["ACC100"]
    assert not result.failed()


def test_registry_ids_are_well_formed() -> None:
    rules = registry.all_rules()
    assert len({r.id for r in rules}) == len(rules)
    for rule in rules:
        assert len(rule.id) == 6 and rule.id[3:].isdigit()
        assert rule.title and rule.description


def test_official_schema_failure_is_sch002(repo: Path) -> None:
    edit(repo / "master-data/product.bitol.yaml", "status: active", "status: 42")
    result = lint(repo)
    assert "SCH002" in ids(result)
    assert result.failed()


def test_misspelled_nested_key_is_str001_on_its_line(repo: Path) -> None:
    path = repo / "master-data/product.odpi.yaml"
    edit(
        path,
        "      productID: customer-360\n",
        "      productID: customer-360\n      prodcutOwner: x\n",
    )
    result = lint(repo)
    found = [f for f in result.findings if f.rule_id == "STR001"]
    assert len(found) == 1
    assert found[0].location is not None
    assert found[0].location.pointer.endswith("/prodcutOwner")
    assert found[0].location.line == 10
    assert "SCH002" not in ids(result)


def test_dependency_cycle_is_ref012(repo: Path) -> None:
    edit(
        repo / "source-aligned/product.bitol.yaml",
        "inputPorts:\n",
        f"inputPorts:\n  - name: net-revenue\n    version: 1.4.0\n    contractId: {NET_REVENUE}\n",
    )
    found = [f for f in lint(repo).findings if f.rule_id == "REF012"]
    assert len(found) == 1
    assert "analytical -> source-aligned -> analytical" in found[0].message


def test_missing_owner_is_pol001(repo: Path) -> None:
    edit(repo / "master-data/product.bitol.yaml", "role: owner", "role: steward")
    assert "POL001" in ids(lint(repo))


def test_output_port_without_contract_is_pol002(repo: Path) -> None:
    path = repo / "operational/product.bitol.yaml"
    text = path.read_text(encoding="utf-8")
    head, _, tail = text.partition("outputPorts:")
    lines = tail.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if "contractId:" in line)
    del lines[index]
    path.write_text(head + "outputPorts:" + "".join(lines), encoding="utf-8")
    assert "POL002" in ids(lint(repo))


def test_property_without_classification_is_pol003(repo: Path) -> None:
    edit(
        repo / "master-data/contracts/customer-360.odcs.yaml",
        "        classification: confidential\n",
        "",
    )
    found = [f for f in lint(repo).findings if f.rule_id == "POL003"]
    assert len(found) == 1 and found[0].location and found[0].location.line


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ("arn:aws:s3:::example-bucket", "NEU001"),
        ("'123456789012'", "NEU002"),
        ("Stored in us-east-1", "NEU003"),
        ("athena.us-west-2.amazonaws.com", "NEU004"),
    ],
)
def test_platform_values_are_neu(repo: Path, value: str, rule: str) -> None:
    edit(
        repo / "master-data/contracts/customer-360.odcs.yaml",
        "        description: Persistent ID of the merged customer record\n",
        f"        description: {value}\n",
    )
    assert rule in ids(lint(repo))


def test_contract_servers_are_neu005(repo: Path) -> None:
    path = repo / "master-data/contracts/customer-360.odcs.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "servers:\n  - server: prod\n    type: local\n",
        encoding="utf-8",
    )
    assert "NEU005" in ids(lint(repo))


# --- configuration ----------------------------------------------------------


def write_config(repo: Path, text: str) -> None:
    (repo / "dpspec.yaml").write_text(text, encoding="utf-8")


def break_classification(repo: Path) -> None:
    edit(
        repo / "master-data/contracts/customer-360.odcs.yaml",
        "        classification: confidential\n",
        "",
    )


def test_severity_override_and_threshold(repo: Path) -> None:
    break_classification(repo)
    write_config(repo, "version: 1\nrules:\n  POL003: warning\n")
    result = lint(repo)
    assert [f.severity for f in result.findings] == [Severity.WARNING]
    assert not result.failed()
    write_config(repo, "version: 1\nfailOn: warning\nrules:\n  POL003: warning\n")
    assert lint(repo).failed()


def test_rule_can_be_turned_off(repo: Path) -> None:
    break_classification(repo)
    write_config(repo, "version: 1\nrules:\n  POL003: off\n")
    assert lint(repo).findings == []


def test_suppression_with_reason(repo: Path) -> None:
    break_classification(repo)
    write_config(
        repo,
        "version: 1\nsuppressions:\n"
        "  - rule: POL003\n    path: master-data/contracts/*.odcs.yaml\n"
        "    reason: Classification is being agreed with the privacy team.\n",
    )
    result = lint(repo)
    assert result.findings == []
    assert len(result.suppressed) == 1
    assert result.suppressed[0][1].reason.startswith("Classification")


def test_suppression_pointer_must_match(repo: Path) -> None:
    break_classification(repo)
    write_config(
        repo,
        "version: 1\nsuppressions:\n"
        "  - rule: POL003\n    path: '*'\n    pointer: /schema/1\n    reason: Other object.\n",
    )
    assert "POL003" in ids(lint(repo))


def test_suppression_without_reason_is_cfg001_and_ignored(repo: Path) -> None:
    break_classification(repo)
    write_config(repo, "version: 1\nsuppressions:\n  - rule: POL003\n    path: '*'\n")
    result = lint(repo)
    assert ids(result) == ["CFG001", "POL003"]
    assert result.suppressed == []


@pytest.mark.parametrize(
    "text",
    [
        "version: 2\n",
        "version: 1\nrules:\n  POL003: loud\n",
        "version: 1\nrules:\n  XYZ999: off\n",
        "version: 1\nunknown: true\n",
        "version: [\n",
    ],
)
def test_invalid_config_is_cfg002(repo: Path, text: str) -> None:
    write_config(repo, text)
    result = lint(repo)
    assert ids(result) == ["CFG002"]
    assert result.findings[0].location and result.findings[0].location.file == "dpspec.yaml"


def test_findings_are_deterministic(repo: Path) -> None:
    break_classification(repo)
    edit(repo / "master-data/product.bitol.yaml", "role: owner", "role: steward")
    first, second = lint(repo).findings, lint(repo).findings
    assert first == second and len(first) == 2
