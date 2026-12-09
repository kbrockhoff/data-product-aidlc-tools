"""Components and bindings: valid documents lint clean, and links resolve."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from dpspec.lint import lint

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
CUSTOMER_360 = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"

COMPONENTS = {
    "customer-merge": f"""\
apiVersion: dpspec/v1
kind: DataComponent
id: customer-merge
type: transformation
description: Matches source records and merges them into one customer.
spec:
  inputs:
    - port: crm-system
    - port: billing-system
  outputs:
    - contractId: {CUSTOMER_360}
      object: customers
  engine: sql
  code:
    path: transform/customer_merge.sql
""",
    "nightly": """\
apiVersion: dpspec/v1
kind: DataComponent
id: nightly
type: schedule
spec:
  trigger:
    daily: {time: "05:00", timezone: UTC}
  runs: [customer-merge]
  dependsOn:
    - port: crm-system
  retries:
    attempts: 3
    delay: {value: 10, unit: minute}
  freshness:
    by: {time: "06:00", timezone: UTC}
""",
    "customer-storage": f"""\
apiVersion: dpspec/v1
kind: DataComponent
id: customer-storage
type: storage
appliesTo:
  - contractId: {CUSTOMER_360}
    object: customers
spec:
  tableFormat: iceberg
  zone: consumption
  partitioning:
    - property: customer_since
      transform: year
  retention:
    rows: {{value: 7, unit: year, element: customer_since}}
    snapshots: {{value: 30, unit: day}}
  sizing: m
""",
    "customer-access": f"""\
apiVersion: dpspec/v1
kind: DataComponent
id: customer-access
type: accessPolicy
appliesTo:
  - port: customer-tables
  - contractId: {CUSTOMER_360}
spec:
  sensitivity: confidential
  regulations: [gdpr]
  permittedPurposes: [customer service, marketing with consent]
  policies:
    - path: policies/customer-360.policy.yaml
""",
    "customer-signals": """\
apiVersion: dpspec/v1
kind: DataComponent
id: customer-signals
type: observability
appliesTo:
  - port: customer-lookup-api
spec:
  signals:
    - name: merge freshness
      kind: freshness
      threshold: {operator: "<=", value: 15, unit: minute}
      severity: page
    - name: daily volume
      kind: volume
      severity: ticket
""",
}

BINDING = """\
apiVersion: dpspec/v1
kind: Binding
target: aws-lakehouse
environment: dev
settings:
  namePrefix: exco-dev
  tenant: customers
  region: us-east-1
  accountId: "123456789012"
secretRefs:
  catalogToken: aws-ssm:/exco/dev/catalog-token
"""


def add_components(repo: Path) -> Path:
    product = repo / "master-data"
    (product / "components").mkdir()
    for name, text in COMPONENTS.items():
        (product / "components" / f"{name}.component.yaml").write_text(text, encoding="utf-8")
    (product / "bindings").mkdir()
    (product / "bindings" / "aws-lakehouse.dev.yaml").write_text(BINDING, encoding="utf-8")
    (product / "transform").mkdir()
    (product / "transform" / "customer_merge.sql").write_text("select 1\n", encoding="utf-8")
    links = "".join(
        f"  - type: dpspecComponent\n    url: dpspec:components/{name}.component.yaml\n"
        for name in COMPONENTS
    )
    bitol = product / "product.bitol.yaml"
    bitol.write_text(
        bitol.read_text(encoding="utf-8") + "\nauthoritativeDefinitions:\n" + links,
        encoding="utf-8",
    )
    return product


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    add_components(target)
    return target


def rules(repo: Path) -> list[str]:
    return sorted({f.rule_id for f in lint(repo).findings})


def test_valid_components_and_binding_lint_clean(repo: Path) -> None:
    result = lint(repo)
    assert result.findings == [], [(f.rule_id, f.message) for f in result.findings]


def test_platform_values_are_allowed_in_bindings(repo: Path) -> None:
    text = (repo / "master-data/bindings/aws-lakehouse.dev.yaml").read_text(encoding="utf-8")
    assert "us-east-1" in text and "123456789012" in text
    assert rules(repo) == []


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_cron_expression_is_not_a_schedule(repo: Path) -> None:
    edit(
        repo / "master-data/components/nightly.component.yaml",
        '    daily: {time: "05:00", timezone: UTC}\n',
        '    cron: "0 5 * * *"\n',
    )
    assert rules(repo) == ["SCH003"]


def test_row_filter_is_not_expressible_in_access_policy(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-access.component.yaml",
        "  sensitivity: confidential\n",
        "  sensitivity: confidential\n  rowFilter: region = 'EU'\n",
    )
    assert rules(repo) == ["SCH003"]


def test_plain_relative_link_is_accepted(repo: Path) -> None:
    edit(
        repo / "master-data/product.bitol.yaml",
        "url: dpspec:components/nightly.component.yaml",
        "url: components/nightly.component.yaml",
    )
    assert rules(repo) == []


def test_unknown_schema_object_is_ref016(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-storage.component.yaml",
        "    object: customers\n",
        "    object: clients\n",
    )
    assert rules(repo) == ["REF016"]


def test_unknown_transformation_in_schedule_is_ref016(repo: Path) -> None:
    edit(
        repo / "master-data/components/nightly.component.yaml",
        "runs: [customer-merge]",
        "runs: [x]",
    )
    assert rules(repo) == ["REF016"]


def test_code_path_outside_repository_is_ref015(repo: Path) -> None:
    edit(
        repo / "master-data/components/customer-merge.component.yaml",
        "path: transform/customer_merge.sql",
        "path: ../../../../etc/hosts",
    )
    assert rules(repo) == ["REF015"]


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
    assert rules(repo) == expected


def test_secret_ref_must_be_a_reference(repo: Path) -> None:
    edit(
        repo / "master-data/bindings/aws-lakehouse.dev.yaml",
        "catalogToken: aws-ssm:/exco/dev/catalog-token",
        "catalogToken: s3cr3t-value",
    )
    assert rules(repo) == ["SCH004"]
