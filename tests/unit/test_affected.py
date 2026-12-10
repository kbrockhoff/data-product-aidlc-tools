"""Selecting changed and affected products for CI (spec FR-072)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from dpspec.cli import EXIT_ERROR, EXIT_OK, app
from dpspec.diff.affected import affected_products
from dpspec.model.resolve import load_model
from typer.testing import CliRunner

from .conftest import EXAMPLES, git

CONSUMERS = {"ai-ready", "analytical", "machine-learning"}  # consume Customer 360
runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    work = tmp_path / "repo"
    shutil.copytree(EXAMPLES, work)
    (work / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    (work / "README.md").write_text("x\n", encoding="utf-8")
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "base", cwd=work)
    git("tag", "base", cwd=work)
    return work


def affected(repo: Path) -> set[str]:
    model, _ = load_model(repo)
    return affected_products(repo, "base", model)


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_nothing_changed(repo: Path) -> None:
    assert affected(repo) == set()


def test_fixture_change_affects_product_and_its_consumers(repo: Path) -> None:
    (repo / "master-data/transform/customer_merge.sql").write_text("select 2\n", "utf-8")
    assert affected(repo) == {"master-data", *CONSUMERS}


def test_leaf_product_change_affects_only_itself(repo: Path) -> None:
    append(repo / "ai-ready/product.odpi.yaml", "# note\n")
    assert affected(repo) == {"ai-ready"}


def test_files_outside_products_affect_none(repo: Path) -> None:
    append(repo / "README.md", "more\n")
    assert affected(repo) == set()


def test_configuration_affects_all(repo: Path) -> None:
    append(repo / "dpspec.yaml", "failOn: error\n")
    assert affected(repo) == {p.directory for p in load_model(repo)[0].products}


def test_cli_limits_translate_and_test(repo: Path) -> None:
    result = runner.invoke(app, ["translate", str(repo), "--check", "--affected-since", "base"])
    assert result.exit_code == EXIT_OK, result.output
    assert "Checked 0 output directory(ies)." in result.stdout
    assert "Products affected since base: none" in result.stderr
    (repo / "master-data/transform/customer_merge.sql").write_text("select 2\n", "utf-8")
    tested = runner.invoke(app, ["test", str(repo), "--affected-since", "base"])
    assert tested.exit_code == EXIT_OK, tested.output
    assert "Tested 1 item(s)" in tested.stdout


def test_cli_unknown_ref_exits_2(repo: Path) -> None:
    result = runner.invoke(app, ["translate", str(repo), "--check", "--affected-since", "nope"])
    assert result.exit_code == EXIT_ERROR
