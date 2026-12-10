"""A translator released outside this repository (spec user story 7, SC-006).

CI installs tests/third_party/dpspec-data-dictionary into the environment and
sets DPSPEC_REQUIRE_THIRD_PARTY=1, so these tests cannot silently skip there.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path

import pytest
from dpspec.cli import EXIT_OK, app
from dpspec.translate import registry
from dpspec.translate.run import translate
from typer.testing import CliRunner

from .conftest import EXAMPLES

INSTALLED = importlib.util.find_spec("dpspec_data_dictionary") is not None
if not INSTALLED and os.environ.get("DPSPEC_REQUIRE_THIRD_PARTY") == "1":
    raise RuntimeError("dpspec-data-dictionary is not installed")
pytestmark = pytest.mark.skipif(not INSTALLED, reason="sample translator not installed")

ALLOW = (
    "version: 1\nrules:\n  ACC100: off\n"
    "translators:\n  allow: [aws-lakehouse, dbt, data-dictionary]\n"
)
runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    (target / "master-data/bindings/data-dictionary.dev.yaml").write_text(
        "apiVersion: dpspec/v1\nkind: Binding\ntarget: data-dictionary\nenvironment: dev\n"
        "settings:\n  title: Customer 360 data dictionary\n",
        encoding="utf-8",
    )
    return target


def test_not_loaded_unless_allowed(repo: Path) -> None:
    (repo / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    assert "data-dictionary" not in registry.load(None)
    result = translate(repo, targets={"data-dictionary"})
    assert [f.rule_id for f in result.findings] == ["TRN006"]
    listing = runner.invoke(app, ["targets", str(repo)])
    assert "data-dictionary 0.3.0" in listing.stdout and "not allowed" in listing.stdout


def test_runs_from_the_allow_list(repo: Path) -> None:
    (repo / "dpspec.yaml").write_text(ALLOW, encoding="utf-8")
    listing = runner.invoke(app, ["targets", str(repo)])
    assert listing.exit_code == EXIT_OK
    line = next(x for x in listing.stdout.splitlines() if x.startswith("data-dictionary"))
    assert "0.3.0" in line and "dpspec-data-dictionary" in line and "\tallowed" in line
    assert "schema          dictionary:" in listing.stdout
    result = runner.invoke(app, ["translate", str(repo), "--target", "data-dictionary"])
    assert result.exit_code == EXIT_OK, result.output
    text = (repo / "master-data/generated/data-dictionary/dev/dictionary.md").read_text("utf-8")
    assert text.startswith("# Customer 360 data dictionary")
    assert "| customer_id | string | yes | confidential |" in text
    check = runner.invoke(app, ["translate", str(repo), "--target", "data-dictionary", "--check"])
    assert check.exit_code == EXIT_OK, check.output
