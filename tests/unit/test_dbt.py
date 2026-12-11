"""dbt translator (spec user story 4, SC-002; plan "dbt translator"; research R5)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from dpspec.translate import Translator
from dpspec.translate.run import translate
from dpspec_dbt import DbtTranslator, data_type, literal, pass_condition
from ruamel.yaml import YAML

from .conftest import EXAMPLES

OUT = "master-data/generated/dbt/dev"
CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
BINDING = "master-data/bindings/dbt.dev.yaml"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    shutil.rmtree(target / "master-data/generated")  # start without committed output
    (target / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    return target


def run(repo: Path, **kwargs: Any) -> Any:
    translators: dict[str, Translator] = {"dbt": DbtTranslator()}
    return translate(repo, targets={"dbt"}, translators=translators, **kwargs)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def models(repo: Path) -> dict[str, dict[str, Any]]:
    data: Any = YAML(typ="safe").load((repo / OUT / "models/_dpspec_models.yml").read_text("utf-8"))
    return {m["name"]: m for m in data["models"]}


def column(model: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in model["columns"] if c["name"] == name)


def test_acceptance_product_translates(repo: Path) -> None:
    result = run(repo)
    assert {f.rule_id for f in result.findings} <= {"TRN002", "TRN003"}
    assert result.written == [OUT]
    found = models(repo)
    assert sorted(found) == ["customer_consents", "customer_source_ids", "customers"]
    customers = found["customers"]
    assert customers["config"]["contract"] == {"enforced": True}
    assert customers["config"]["materialized"] == "table"
    assert customers["config"]["meta"]["dpspec"]["classification"] == "confidential"
    key = column(customers, "customer_id")
    assert key["data_type"] == "varchar"
    assert {"type": "primary_key"} in key["constraints"]
    assert key["config"]["meta"] == {"classification": "confidential"}
    assert "Quality:\n- No more than 1%" in customers["description"]


def test_dbt_112_layout(repo: Path) -> None:
    run(repo)
    text = (repo / OUT / "models/_dpspec_models.yml").read_text("utf-8")
    assert "data_tests:" in text and "\n    tests:" not in text
    assert "arguments:" in text
    for model in models(repo).values():
        assert set(model) <= {
            "name",
            "description",
            "config",
            "constraints",
            "data_tests",
            "columns",
        }


def test_composite_primary_key_is_a_model_constraint(repo: Path) -> None:
    run(repo)
    ids = models(repo)["customer_source_ids"]
    assert ids["constraints"] == [
        {"type": "primary_key", "columns": ["source_system", "source_id"]}
    ]
    assert all({"type": "primary_key"} not in c.get("constraints", []) for c in ids["columns"])


def test_percent_threshold_uses_generic_test(repo: Path) -> None:
    run(repo)
    tests = column(models(repo)["customers"], "segment")["data_tests"]
    metric = next(
        t["dpspec_odcs_metric"] for t in tests if isinstance(t, dict) and "dpspec_odcs_metric" in t
    )
    assert metric["arguments"] == {
        "value_sql": "sum(case when segment is null then 1 else 0 end)",
        "pass_condition": "<= 3",
        "percent": True,
    }
    macro = (repo / OUT / "macros/dpspec_odcs_metric.sql").read_text("utf-8")
    assert "{% test dpspec_odcs_metric(" in macro


def test_sql_rule_becomes_singular_test(repo: Path) -> None:
    edit(
        repo / CONTRACT,
        "    quality:\n      - id: no_duplicate_customers\n",
        "    quality:\n      - id: has_rows\n        type: sql\n"
        "        query: SELECT COUNT(*) FROM {object}\n        mustBeGreaterThan: 0\n"
        "      - id: no_duplicate_customers\n",
    )
    run(repo)
    sql = (repo / OUT / "tests/customers__has_rows.sql").read_text("utf-8")
    assert "FROM {{ ref('customers') }}" in sql
    assert "where not (value > 0)" in sql


def test_athena_types(repo: Path) -> None:
    edit(repo / BINDING, "adapter: duckdb", "adapter: athena")
    run(repo)
    updated = column(models(repo)["customers"], "updated_at")
    assert updated["data_type"] == "timestamp(6)"


def test_unknown_adapter_is_invalid(repo: Path) -> None:
    edit(repo / BINDING, "adapter: duckdb", "adapter: oracle")
    assert {f.rule_id for f in run(repo).findings} == {"TRN005"}


def test_deterministic(repo: Path) -> None:
    run(repo)
    first = {p: p.read_bytes() for p in (repo / OUT).rglob("*") if p.is_file()}
    assert not {f.rule_id for f in run(repo, check=True).findings} & {"TRN004"}
    run(repo)
    assert {p: p.read_bytes() for p in (repo / OUT).rglob("*") if p.is_file()} == first


@pytest.mark.parametrize(
    ("prop", "adapter", "expected"),
    [
        ({"logicalType": "string"}, "duckdb", "varchar"),
        ({"logicalType": "integer"}, "duckdb", "bigint"),
        ({"logicalType": "integer", "logicalTypeOptions": {"format": "i32"}}, "duckdb", "integer"),
        ({"logicalType": "integer", "logicalTypeOptions": {"format": "i128"}}, "athena",
         "decimal(38,0)"),
        ({"logicalType": "number"}, "athena", "double"),
        ({"logicalType": "number", "logicalTypeOptions": {"format": "f32"}}, "athena", "real"),
        ({"logicalType": "timestamp", "logicalTypeOptions": {"timezone": True}}, "athena",
         "timestamp(6) with time zone"),
        ({"logicalType": "time"}, "athena", "varchar"),
        ({"logicalType": "string", "physicalType": "varchar(20)"}, "duckdb", "varchar(20)"),
        ({"logicalType": "object"}, "duckdb", None),
    ],
)  # fmt: skip
def test_data_type(prop: dict[str, Any], adapter: str, expected: str | None) -> None:
    assert data_type(prop, adapter) == expected


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"mustBe": 0}, "= 0"),
        ({"mustBeLessOrEqualTo": 3}, "<= 3"),
        ({"mustNotBe": "x"}, "<> 'x'"),
        ({"mustBeBetween": [1, 5]}, "between 1 and 5"),
        ({"mustNotBeBetween": [1, 5]}, "not between 1 and 5"),
        ({}, None),
    ],
)
def test_pass_condition(rule: dict[str, Any], expected: str | None) -> None:
    assert pass_condition(rule) == expected


def test_literal_escapes_quotes() -> None:
    assert literal("O'Brien") == "'O''Brien'"
    assert literal(True) == "true" and literal(None) == "null" and literal(2) == "2"
