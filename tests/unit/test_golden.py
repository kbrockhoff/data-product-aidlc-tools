"""Committed translator output for the examples is current (SC-004, SC-008, FR-067)."""

from __future__ import annotations

import shutil
from pathlib import Path

from dpspec.translate.run import translate

from .conftest import EXAMPLES


def test_committed_example_output_is_current(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(EXAMPLES, repo)
    result = translate(repo, check=True)
    assert [f for f in result.findings if f.rule_id == "TRN004"] == []
    assert {o.directory for o in result.outputs} == {
        "master-data/generated/aws-lakehouse/dev",
        "master-data/generated/dbt/dev",
    }


def test_hand_edit_fails_check(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(EXAMPLES, repo)
    tables = repo / "master-data/generated/aws-lakehouse/dev/tables.tf"
    tables.write_text(tables.read_text("utf-8").replace("ICEBERG", "PARQUET"), "utf-8")
    result = translate(repo, check=True)
    assert [f.location.file for f in result.findings if f.rule_id == "TRN004" and f.location] == [
        "master-data/generated/aws-lakehouse/dev/tables.tf"
    ]
    assert result.failed()
