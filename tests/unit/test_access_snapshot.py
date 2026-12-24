"""ACC020-ACC022: the authztools snapshot agrees with the contract (research R4, D4)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from dpspec.findings import Finding
from dpspec.lint import lint

from .conftest import EXAMPLES

POLICY = "master-data/policies/customer-360"
CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
COMPONENT = "master-data/components/customer-access.component.yaml"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    return target


def acc(repo: Path) -> list[Finding]:
    return [f for f in lint(repo).findings if f.rule_id.startswith("ACC02")]


def entities(repo: Path) -> list[dict[str, Any]]:
    return json.loads((repo / POLICY / "entities.json").read_text(encoding="utf-8"))


def save(repo: Path, data: list[dict[str, Any]]) -> None:
    (repo / POLICY / "entities.json").write_text(json.dumps(data), encoding="utf-8")


def drop(repo: Path, etype: str, eid: str) -> None:
    data = entities(repo)
    kept = [e for e in data if e["uid"] != {"type": etype, "id": eid}]
    assert len(kept) == len(data) - 1
    save(repo, kept)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_example_snapshot_agrees_with_the_contract(repo: Path) -> None:
    assert acc(repo) == []


def test_missing_column_entity_is_acc021_at_the_contract_property(repo: Path) -> None:
    drop(repo, "Column", "consumption.customers.segment")
    [finding] = acc(repo)
    assert finding.rule_id == "ACC021"
    assert "column consumption.customers.segment" in finding.message
    assert finding.location is not None and finding.location.file == CONTRACT


def test_missing_table_entity_is_acc021(repo: Path) -> None:
    drop(repo, "Table", "consumption.customer_consents")
    assert [(f.rule_id, "table customer_consents" in f.message) for f in acc(repo)] == [
        ("ACC021", True)
    ]


def test_under_classified_column_in_the_snapshot_is_acc022(repo: Path) -> None:
    data = entities(repo)
    for e in data:
        if e["uid"]["id"] == "consumption.customers.customer_id":
            e["attrs"]["classification"] = 1
    save(repo, data)
    [finding] = acc(repo)
    assert finding.rule_id == "ACC022"
    assert "is internal in the snapshot" in finding.message
    assert "contract makes it confidential" in finding.message


def test_contract_change_the_snapshot_does_not_follow_is_acc022(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "      - name: segment\n        logicalType: string\n        classification: internal",
        "      - name: segment\n        logicalType: string\n        classification: confidential",
    )
    assert [f.rule_id for f in acc(repo)] == ["ACC022"]


def test_classification_without_a_tag_value_is_acc022(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "      - name: segment\n        logicalType: string\n        classification: internal",
        "      - name: segment\n        logicalType: string\n        classification: restricted",
    )
    [finding] = acc(repo)
    assert finding.rule_id == "ACC022"
    assert "'restricted' has no value in LF-Tag column_sensitivity" in finding.message


def test_component_sensitivity_without_a_tag_value_is_acc022(repo: Path) -> None:
    edit(repo / COMPONENT, "sensitivity: confidential", "sensitivity: restricted")
    findings = acc(repo)
    assert {f.rule_id for f in findings} == {"ACC022"}
    assert all(f.location is not None and f.location.file == COMPONENT for f in findings)


def test_unreadable_snapshot_is_acc020(repo: Path) -> None:
    (repo / POLICY / "entities.json").write_text("{not json", encoding="utf-8")
    [finding] = acc(repo)
    assert finding.rule_id == "ACC020"
    assert finding.location is not None and finding.location.file == COMPONENT


def test_no_check_without_a_lake_formation_target(repo: Path) -> None:
    edit(
        repo / POLICY / "authztools.yaml",
        "targets:\n  aws-lf:\n    kind: lakeformation\n    config: targets/lakeformation.yaml\n",
        "targets: {}\n",
    )
    drop(repo, "Table", "consumption.customer_consents")
    assert acc(repo) == []


def test_column_and_table_tags_may_use_different_rank_scales(repo: Path) -> None:
    edit(
        repo / POLICY / "targets/lakeformation.yaml",
        "    level: column\n    attribute: classification\n"
        "    values: {public: 0, internal: 1, confidential: 2}",
        "    level: column\n    attribute: classification\n"
        "    values: {public: 0, internal: 10, confidential: 20}",
    )
    data = entities(repo)
    for e in data:
        if e["uid"]["type"] == "Column":
            e["attrs"]["classification"] *= 10
    save(repo, data)
    assert acc(repo) == []


def test_non_string_physical_type_does_not_abort_lint(repo: Path) -> None:
    edit(repo / CONTRACT, "physicalType: table", "physicalType: []")
    result = lint(repo)
    assert not any(f.rule_id == "ACC021" and "customers" in f.message for f in result.findings)


def test_numeric_target_id_does_not_abort_lint(repo: Path) -> None:
    edit(
        repo / POLICY / "authztools.yaml",
        "targets:\n  aws-lf:\n",
        "targets:\n  123: {kind: other}\n  aws-lf:\n",
    )
    assert acc(repo) == []
