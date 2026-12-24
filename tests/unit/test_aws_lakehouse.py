"""AWS lakehouse translator (spec user story 4, SC-002, SC-005; plan R3)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from dpspec.translate import Translator
from dpspec.translate.run import translate
from dpspec_aws_lakehouse import AwsLakehouseTranslator, iceberg_type

from .conftest import EXAMPLES

OUT = "master-data/generated/aws-lakehouse/dev"
BINDING = "master-data/bindings/aws-lakehouse.dev.yaml"
STORAGE = "master-data/components/customer-storage.component.yaml"
CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
AUTHZ = "master-data/policies/customer-360/authztools.yaml"
LF_TARGET = "targets:\n  aws-lf:\n    kind: lakeformation\n    config: targets/lakeformation.yaml\n"


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    shutil.rmtree(target / "master-data/generated")  # start without committed output
    (target / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    return target


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The example with a policy that has no Lake Formation target: dpspec writes the LF-tags."""
    target = _copy(tmp_path)
    edit(target / AUTHZ, LF_TARGET, "targets: {}\n")
    return target


@pytest.fixture
def delegated(tmp_path: Path) -> Path:
    """The example as committed: authztools owns Lake Formation (research R4, D4)."""
    return _copy(tmp_path)


def run(repo: Path, **kwargs: Any) -> Any:
    translators: dict[str, Translator] = {"aws-lakehouse": AwsLakehouseTranslator()}
    return translate(repo, targets={"aws-lakehouse"}, translators=translators, **kwargs)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def rules(result: Any) -> set[str]:
    return {f.rule_id for f in result.findings}


def test_acceptance_product_translates(repo: Path) -> None:
    result = run(repo)
    assert rules(result) <= {"TRN002", "TRN003"}, result.findings
    assert result.written == [OUT]
    out = repo / OUT
    assert sorted(p.name for p in out.iterdir()) == [
        "dpspec-coverage.json",
        "lf_tags.tf",
        "outputs.tf",
        "tables.tf",
        "variables.tf",
        "versions.tf",
    ]
    tables = (out / "tables.tf").read_text(encoding="utf-8")
    for table in ("customers", "customer_source_ids", "customer_consents"):
        assert f'resource "aws_s3tables_table" "{table}"' in tables
    assert "prevent_destroy = true" in tables and "ignore_changes  = [metadata]" in tables
    assert "max_snapshot_age_hours = 720" in tables
    tags = (out / "lf_tags.tf").read_text(encoding="utf-8")
    assert '"aws_lakeformation_resource_lf_tag"' in tags
    assert "aws_lakeformation_resource_lf_tags" not in tags  # never the plural (R3)
    assert 'contains(["gdpr"], each.key)' in tags
    # The API port's document-shaped contract is not a table.
    assert "customer_record" not in tables


def test_table_tag_is_most_restrictive(repo: Path) -> None:
    run(repo)
    tags = (repo / OUT / "lf_tags.tf").read_text(encoding="utf-8")
    block = tags[tags.index('"customers_sensitivity"') :]
    assert 'value = "confidential"' in block.split("}\n\n", 2)[0] + block


def test_output_is_deterministic(repo: Path) -> None:
    run(repo)
    first = {p.name: p.read_bytes() for p in (repo / OUT).iterdir()}
    run(repo)
    assert {p.name: p.read_bytes() for p in (repo / OUT).iterdir()} == first
    assert not rules(run(repo, check=True)) & {"TRN004"}


def test_only_the_binding_changes_the_platform(repo: Path) -> None:
    edit(repo / BINDING, "  tenant: customers\n", "  tenant: customers\n  domain: customer\n")
    run(repo)
    assert "var.lf_tag_vocabulary.domain.key" in (repo / OUT / "lf_tags.tf").read_text("utf-8")


def test_unenforceable_classification_fails_and_writes_nothing(repo: Path) -> None:
    edit(
        repo / BINDING,
        "  tenant: customers\n",
        "  tenant: customers\n  classificationMap:\n    internal: internal\n",
    )
    result = run(repo)
    errors = [f for f in result.findings if f.rule_id == "TRN001"]
    assert errors and all("classification confidential" in f.message for f in errors)
    assert any(f.location and f.location.file.endswith(".odcs.yaml") for f in errors)
    assert result.written == [] and not (repo / "master-data/generated").exists()


def test_unknown_regulation_fails(repo: Path) -> None:
    edit(repo / BINDING, "  tenant: customers\n", "  tenant: customers\n  regulations: [hipaa]\n")
    result = run(repo)
    assert any(f.rule_id == "TRN001" and "regulation gdpr" in f.message for f in result.findings)


def test_row_retention_fails(repo: Path) -> None:
    edit(
        repo / STORAGE,
        "    snapshots: {value: 30, unit: day}\n",
        "    snapshots: {value: 30, unit: day}\n    rows: {value: 7, unit: year}\n",
    )
    result = run(repo)
    assert any(f.rule_id == "TRN001" and "row retention" in f.message for f in result.findings)


def test_partitioning_is_unsupported_without_failing(repo: Path) -> None:
    edit(
        repo / STORAGE,
        "  zone: consumption\n",
        "  zone: consumption\n  partitioning:\n"
        "    - {property: customer_since, transform: month}\n",
    )
    result = run(repo)
    assert "TRN002" in rules(result) and "TRN001" not in rules(result)
    assert result.written == [OUT]


def test_invalid_settings(repo: Path) -> None:
    edit(repo / BINDING, "  tenant: customers\n", "  tenant: customers\n  colour: blue\n")
    assert rules(run(repo)) == {"TRN005"}


@pytest.mark.parametrize(
    ("prop", "expected"),
    [
        ({"logicalType": "string"}, "string"),
        ({"logicalType": "string", "logicalTypeOptions": {"format": "uuid"}}, "uuid"),
        ({"logicalType": "integer"}, "long"),
        ({"logicalType": "integer", "logicalTypeOptions": {"format": "i32"}}, "int"),
        ({"logicalType": "integer", "logicalTypeOptions": {"format": "i128"}}, "decimal(38,0)"),
        ({"logicalType": "number"}, "double"),
        ({"logicalType": "number", "logicalTypeOptions": {"format": "f32"}}, "float"),
        ({"logicalType": "number", "physicalType": "decimal(12, 2)"}, "decimal(12,2)"),
        ({"logicalType": "timestamp"}, "timestamp"),
        ({"logicalType": "timestamp", "logicalTypeOptions": {"timezone": True}}, "timestamptz"),
        ({"logicalType": "date"}, "date"),
        ({"logicalType": "boolean"}, "boolean"),
        ({"logicalType": "string", "physicalType": "varchar(20)"}, "string"),
        ({"logicalType": "object"}, None),
        ({"logicalType": "array"}, None),
    ],
)
def test_iceberg_type(prop: dict[str, Any], expected: str | None) -> None:
    assert iceberg_type(prop) == expected


def test_tables_with_the_same_name_fail_with_a_clear_message(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "  - name: customer_source_ids\n",
        "  - name: customer_source_ids\n    physicalName: customers\n",
    )
    result = run(repo)
    failures = [f for f in result.findings if f.rule_id == "TRN008"]
    assert failures and "two tables named 'customers'" in failures[0].message
    assert result.written == [] and not (repo / "master-data/generated").exists()


def test_same_object_through_port_and_contract_is_one_table(repo: Path) -> None:
    edit(
        repo / STORAGE,
        "appliesTo:\n",
        "appliesTo:\n  - port: customer-tables\n",
    )
    result = run(repo)
    assert "TRN008" not in rules(result)
    tables = (repo / OUT / "tables.tf").read_text("utf-8")
    assert tables.count('resource "aws_s3tables_table" "customers"') == 1
    assert '"customers_"' not in tables


def test_physical_name_names_the_table_and_outputs_are_keyed_by_zone(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "  - name: customer_consents\n",
        "  - name: customer_consents\n    physicalName: consents\n",
    )
    run(repo)
    tables = (repo / OUT / "tables.tf").read_text("utf-8")
    assert 'name             = "consents"' in tables
    outputs = (repo / OUT / "outputs.tf").read_text("utf-8")
    assert '"consumption/consents" = aws_s3tables_table.consents.arn' in outputs


def test_authztools_lake_formation_target_takes_over_the_lf_tags(delegated: Path) -> None:
    result = run(delegated)
    assert rules(result) <= {"TRN002", "TRN003"}, result.findings
    out = delegated / OUT
    tags = (out / "lf_tags.tf").read_text(encoding="utf-8")
    assert "resource " not in tags
    assert tags.count("# master-data/policies/customer-360/authztools.yaml (target aws-lf).") == 3
    tables = (out / "tables.tf").read_text(encoding="utf-8")
    for table in ("customers", "customer_source_ids", "customer_consents"):
        assert f'name             = "{table}"' in tables
    coverage = json.loads((out / "dpspec-coverage.json").read_text(encoding="utf-8"))
    owned = [e for e in coverage["coverage"] if e["feature"].startswith("classification and")]
    assert len(owned) == 3
    assert {e["status"] for e in owned} == {"approximated"}


def test_binding_domain_is_reported_when_authztools_owns_the_tags(delegated: Path) -> None:
    edit(delegated / BINDING, "  tenant: customers\n", "  tenant: customers\n  domain: customer\n")
    run(delegated)
    out = delegated / OUT
    assert "resource " not in (out / "lf_tags.tf").read_text(encoding="utf-8")
    coverage = json.loads((out / "dpspec-coverage.json").read_text(encoding="utf-8"))
    domain = [e for e in coverage["coverage"] if e["feature"].startswith("domain LF-tag of")]
    assert len(domain) == 3
    assert {e["status"] for e in domain} == {"approximated"}
    assert all("'customer' is not written" in e["reason"] for e in domain)


def test_unknown_classification_does_not_fail_when_authztools_owns_the_tags(
    delegated: Path,
) -> None:
    edit(
        delegated / CONTRACT,
        "      - name: segment\n        logicalType: string\n        classification: internal",
        "      - name: segment\n        logicalType: string\n        classification: secret",
    )
    assert "TRN001" not in rules(run(delegated))  # lint's ACC022 reports it instead


def test_unreadable_policy_project_fails_closed(delegated: Path) -> None:
    # Lint reports ACC020, so translate refuses before the translator runs.
    (delegated / AUTHZ).write_text("- not\n- a mapping\n", encoding="utf-8")
    result = run(delegated)
    assert "TRN009" in rules(result)
    assert result.written == []
