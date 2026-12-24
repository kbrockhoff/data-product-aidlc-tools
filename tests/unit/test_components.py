"""Components and bindings of the Customer 360 acceptance product (examples/master-data)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from dpspec.lint import lint

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
CUSTOMER_360 = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"
PRODUCT = "master-data"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    return target


def rules(repo: Path) -> list[str]:
    return sorted({f.rule_id for f in lint(repo).findings})


def test_acceptance_product_has_the_required_parts() -> None:
    """Intent acceptance criterion 1: input port, two output ports, components."""
    product = EXAMPLES / PRODUCT
    bitol = (product / "product.bitol.yaml").read_text(encoding="utf-8")
    assert "inputPorts:" in bitol and bitol.count("contractId:") >= 2
    kinds = {
        line.split(":", 1)[1].strip()
        for path in (product / "components").glob("*.component.yaml")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("type:")
    }
    assert {"transformation", "schedule", "accessPolicy"} <= kinds
    assert sorted(p.name for p in (product / "bindings").glob("*.yaml")) == [
        "aws-lakehouse.dev.yaml",
        "dbt.dev.yaml",
    ]
    assert any((product / "tests" / "fixtures").rglob("*.csv"))


def test_acceptance_product_lints_with_only_the_policy_warning(repo: Path) -> None:
    result = lint(repo)
    assert [f.rule_id for f in result.findings] == ["ACC100"], [
        (f.rule_id, f.message) for f in result.findings
    ]
    assert result.findings[0].severity.value == "warning"
    assert not result.failed()


def test_platform_values_are_allowed_in_bindings(repo: Path) -> None:
    text = (repo / "master-data/bindings/aws-lakehouse.dev.yaml").read_text(encoding="utf-8")
    assert "us-east-1" in text and "111122223333" in text
    assert rules(repo) == ["ACC100"]


def test_missing_policy_file_is_acc001(repo: Path) -> None:
    (repo / "master-data/policies/customer-360/authztools.yaml").unlink()
    assert rules(repo) == ["ACC001"]


def test_policy_path_outside_repository_is_acc001(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-access.component.yaml",
        "path: policies/customer-360/authztools.yaml",
        "path: ../../../../etc/hosts",
    )
    assert rules(repo) == ["ACC001"]


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_cron_expression_is_not_a_schedule(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-merge-schedule.component.yaml",
        "    every: {value: 5, unit: minute}\n",
        '    cron: "*/5 * * * *"\n',
    )
    assert rules(repo) == sorted(["ACC100", "SCH003"])


def test_row_filter_is_not_expressible_in_access_policy(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-access.component.yaml",
        "  sensitivity: confidential\n",
        "  sensitivity: confidential\n  rowFilter: region = 'EU'\n",
    )
    assert rules(repo) == sorted(["ACC100", "SCH003"])


def test_plain_relative_link_is_accepted(repo: Path) -> None:
    edit(
        repo / "master-data/product.bitol.yaml",
        "url: dpspec:components/customer-merge-schedule.component.yaml",
        "url: components/customer-merge-schedule.component.yaml",
    )
    assert rules(repo) == ["ACC100"]


def test_unknown_schema_object_is_ref016(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-merge.component.yaml",
        "      object: customer_consents\n",
        "      object: consents\n",
    )
    assert rules(repo) == sorted(["ACC100", "REF016"])


def test_unknown_transformation_in_schedule_is_ref016(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-merge-schedule.component.yaml",
        "runs: [customer-merge]",
        "runs: [x]",
    )
    assert rules(repo) == sorted(["ACC100", "REF016"])


def test_code_path_outside_repository_is_ref015(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-merge.component.yaml",
        "path: transform/customer_merge.sql",
        "path: ../../../../etc/hosts",
    )
    assert rules(repo) == sorted(["ACC100", "REF015"])


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("  password: hunter2\n", ["NEU006"]),
        ("  accessKey: AKIAABCDEFGHIJKLMNOP\n", ["NEU006"]),
        ("  apiKey: env:CATALOG_API_KEY\n", []),
    ],
)
def test_secrets_in_bindings(repo: Path, line: str, expected: list[str]) -> None:
    edit(repo / "master-data/bindings/aws-lakehouse.dev.yaml", "  tenant: customers\n", line)
    assert rules(repo) == sorted(["ACC100", *expected])


def test_secret_ref_must_be_a_reference(repo: Path) -> None:
    edit(
        repo / "master-data/bindings/dbt.dev.yaml",
        "warehousePassword: env:CUSTOMER_360_DBT_PASSWORD",
        "warehousePassword: s3cr3t-value",
    )
    assert rules(repo) == sorted(["ACC100", "SCH004"])
