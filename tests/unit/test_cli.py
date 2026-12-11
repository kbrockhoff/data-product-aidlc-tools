"""CLI commands, output formats, and exit codes (spec FR-030 to FR-035)."""

from __future__ import annotations

import json
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
from dpspec.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, app
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
CUSTOMER_360 = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"

runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    # authorization-sdlc-tools is not available, so the examples always report the
    # ACC100 warning. Turn it off; tests that write their own dpspec.yaml replace this.
    (target / "dpspec.yaml").write_text("version: 1\nrules:\n  ACC100: off\n", encoding="utf-8")
    return target


def break_two(repo: Path) -> None:
    contract = repo / "master-data/contracts/customer-360.odcs.yaml"
    contract.write_text(
        contract.read_text(encoding="utf-8").replace(
            "        classification: confidential\n", "", 1
        ),
        encoding="utf-8",
    )
    bitol = repo / "master-data/product.bitol.yaml"
    bitol.write_text(
        bitol.read_text(encoding="utf-8").replace("role: owner", "role: steward"), encoding="utf-8"
    )


def output_validator() -> Draft202012Validator:
    schema = json.loads(files("dpspec.schemas").joinpath("output/v1.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == EXIT_OK
    assert result.stdout.startswith("dpspec ")


def test_standards_lists_pinned_versions() -> None:
    result = runner.invoke(app, ["standards"])
    assert result.exit_code == EXIT_OK
    for expected in ("ODPI ODPS 4.2", "Bitol ODPS 1.1.0", "ODCS 3.2.0"):
        assert expected in result.stdout


def test_lint_examples_exits_0() -> None:
    result = runner.invoke(app, ["lint", str(EXAMPLES)])
    assert result.exit_code == EXIT_OK, result.output
    assert "0 errors" in result.stdout and "ACC100" in result.stdout


def test_lint_findings_exit_1_with_text(repo: Path) -> None:
    break_two(repo)
    result = runner.invoke(app, ["lint", str(repo)])
    assert result.exit_code == EXIT_FINDINGS
    assert "master-data/contracts/customer-360.odcs.yaml" in result.stdout
    assert "POL003" in result.stdout and "POL001" in result.stdout
    assert "fix:" in result.stdout
    assert "2 errors" in result.stdout


def test_lint_json_matches_output_schema_and_is_stable(repo: Path) -> None:
    break_two(repo)
    first = runner.invoke(app, ["lint", str(repo), "--format", "json"])
    second = runner.invoke(app, ["lint", str(repo), "--format", "json"])
    assert first.exit_code == EXIT_FINDINGS
    assert first.stdout == second.stdout
    document = json.loads(first.stdout)
    errors = list(output_validator().iter_errors(document))
    assert not errors, errors
    assert document["summary"]["error"] == 2 and document["summary"]["failed"] is True
    assert sorted(f["ruleId"] for f in document["findings"]) == ["POL001", "POL003"]
    assert all(f["line"] for f in document["findings"])


def test_lint_json_lists_suppressions(repo: Path) -> None:
    break_two(repo)
    (repo / "dpspec.yaml").write_text(
        "version: 1\nsuppressions:\n  - rule: POL003\n    path: '*'\n    reason: Agreed.\n",
        encoding="utf-8",
    )
    document = json.loads(runner.invoke(app, ["lint", str(repo), "-f", "json"]).stdout)
    assert not list(output_validator().iter_errors(document))
    assert [s["ruleId"] for s in document["suppressed"]] == ["POL003"]
    assert document["suppressed"][0]["suppression"]["reason"] == "Agreed."


def test_lint_github_annotations(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    break_two(repo)
    monkeypatch.chdir(repo.parent)
    result = runner.invoke(app, ["lint", "repo", "--format", "github"])
    assert result.exit_code == EXIT_FINDINGS
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert all(line.startswith("::error file=repo/master-data/") for line in lines)
    assert any(",line=" in line and "title=POL003" in line for line in lines)
    assert all("%0AFix%3A" not in line and "%0AFix: " in line for line in lines)


def test_fail_on_warning_threshold(repo: Path) -> None:
    break_two(repo)
    (repo / "dpspec.yaml").write_text(
        "version: 1\nrules:\n  POL003: warning\n  POL001: off\n", encoding="utf-8"
    )
    assert runner.invoke(app, ["lint", str(repo)]).exit_code == EXIT_OK
    (repo / "dpspec.yaml").write_text(
        "version: 1\nfailOn: warning\nrules:\n  POL003: warning\n  POL001: off\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["lint", str(repo)]).exit_code == EXIT_FINDINGS


def test_lint_missing_directory_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["lint", str(tmp_path / "missing")])
    assert result.exit_code == EXIT_ERROR


def test_unknown_format_exits_2() -> None:
    assert runner.invoke(app, ["lint", str(EXAMPLES), "--format", "xml"]).exit_code == EXIT_ERROR


def test_init_scaffold_lints_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["init", "Customer Orders", "--owner", "a@example.com", "--domain", "Sales"]
    )
    assert result.exit_code == EXIT_OK, result.output
    assert (tmp_path / "customer-orders/product.odpi.yaml").is_file()
    assert (tmp_path / "customer-orders/contracts/customer-orders.odcs.yaml").is_file()
    lint = runner.invoke(app, ["lint", "."])
    assert lint.exit_code == EXIT_OK, lint.stdout


def test_init_refuses_non_empty_directory(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "keep.txt").write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["init", "X", "--directory", str(tmp_path / "x")])
    assert result.exit_code == EXIT_ERROR


def test_init_rejects_name_without_letters(tmp_path: Path) -> None:
    result = runner.invoke(app, ["init", "123", "--directory", str(tmp_path / "x")])
    assert result.exit_code == EXIT_ERROR


def _use_source(repo: Path, source: str) -> None:
    shutil.rmtree(repo / "master-data")
    for product in ("analytical", "ai-ready", "machine-learning"):
        path = repo / product / "product.bitol.yaml"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                f"contractId: {CUSTOMER_360}\n",
                f"contractId: {CUSTOMER_360}\n    customProperties:\n"
                f"      - property: dpspecContractSource\n        value: {source}\n",
                1,
            ),
            encoding="utf-8",
        )


def test_lint_fetch_fills_cache_then_works_offline(
    repo: Path, producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    _use_source(repo, f"git+file://{producer}@v3.0.0#contracts/customer-360.odcs.yaml")
    offline = runner.invoke(app, ["lint", str(repo), "-f", "json"])
    assert {f["ruleId"] for f in json.loads(offline.stdout)["findings"]} == {"REF008"}
    fetched = runner.invoke(app, ["lint", str(repo), "--fetch"])
    assert fetched.exit_code == EXIT_OK, fetched.stdout
    assert runner.invoke(app, ["lint", str(repo)]).exit_code == EXIT_OK


def test_lint_fetch_reports_branch_as_ref007(
    repo: Path, producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    _use_source(repo, f"git+file://{producer}@main#contracts/customer-360.odcs.yaml")
    result = runner.invoke(app, ["lint", str(repo), "--fetch", "-f", "json"])
    rules = {f["ruleId"] for f in json.loads(result.stdout)["findings"]}
    assert "REF007" in rules
    assert result.exit_code == EXIT_FINDINGS


def test_github_annotations_use_repository_paths_from_any_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .conftest import git

    work = tmp_path / "work"
    shutil.copytree(EXAMPLES, work / "specs")
    (work / "specs/dpspec.yaml").write_text("version: 1\n", encoding="utf-8")
    git("init", "-q", "-b", "main", cwd=work)
    monkeypatch.chdir(work / "specs" / "master-data")
    result = runner.invoke(app, ["lint", "..", "--format", "github"])
    lines = [line for line in result.stdout.splitlines() if "file=" in line]
    assert lines and all("file=specs/master-data/" in line for line in lines), lines
