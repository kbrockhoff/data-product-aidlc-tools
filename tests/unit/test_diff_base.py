"""Loading the base-ref model for diff (plan: Diff; spec FR-040)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from dpspec.diff.base import DiffError, changed_files, is_spec_file, load_base_model

from .conftest import EXAMPLES, git

CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
CUSTOMER_360 = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with the examples under specs/, committed and tagged base."""
    work = tmp_path / "repo"
    shutil.copytree(EXAMPLES, work / "specs")
    (work / "README.md").write_text("x\n", encoding="utf-8")
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "base", cwd=work)
    git("tag", "base", cwd=work)
    return work


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("p/product.odpi.yaml", True),
        ("product.bitol.yaml", True),
        ("p/contracts/a.odcs.yaml", True),
        ("contracts/a.odcs.yaml", True),
        ("p/components/a.component.yaml", True),
        ("p/bindings/dbt.dev.yaml", True),
        ("p/transform/a.sql", False),
        ("p/policies/a.policy.yaml", False),
        ("p/contracts/notes.md", False),
    ],
)
def test_is_spec_file(path: str, expected: bool) -> None:
    assert is_spec_file(path) is expected


def test_base_model_matches_committed_state(repo: Path) -> None:
    specs = repo / "specs"
    contract = specs / CONTRACT
    contract.write_text(
        contract.read_text(encoding="utf-8").replace("version: ", "version: 9", 1),
        encoding="utf-8",
    )
    shutil.rmtree(specs / "analytical")
    base = load_base_model(specs, "base")
    assert base.ref == "base" and len(base.commit) == 40
    assert base.model.root == specs
    assert "analytical" in {p.directory for p in base.model.products}
    original = (EXAMPLES / CONTRACT).read_text(encoding="utf-8")
    loaded = base.model.contracts[CUSTOMER_360]
    assert loaded.document.path == CONTRACT
    assert f"version: {loaded.version}" in original
    assert loaded.document.positions  # positions refer to the base file


def test_base_does_not_touch_the_working_tree(repo: Path) -> None:
    status = git("status", "--porcelain", cwd=repo)
    load_base_model(repo / "specs", "base")
    assert git("status", "--porcelain", cwd=repo) == status


def test_changed_files_lists_spec_files_only(repo: Path) -> None:
    specs = repo / "specs"
    (specs / CONTRACT).write_text(
        (specs / CONTRACT).read_text(encoding="utf-8") + "# edit\n", encoding="utf-8"
    )
    (specs / "master-data/transform/customer_merge.sql").write_text("select 1\n", "utf-8")
    (specs / "analytical/contracts/new.odcs.yaml").write_text("x: 1\n", encoding="utf-8")
    (specs / "ai-ready/product.odpi.yaml").unlink()
    (repo / "README.md").write_text("y\n", encoding="utf-8")
    assert changed_files(specs, "base") == [
        "ai-ready/product.odpi.yaml",
        "analytical/contracts/new.odcs.yaml",
        CONTRACT,
    ]


def test_changed_files_against_a_later_commit(repo: Path) -> None:
    specs = repo / "specs"
    (specs / CONTRACT).write_text("x: 1\n", encoding="utf-8")
    git("commit", "-q", "-am", "change", cwd=repo)
    assert changed_files(specs, "base") == [CONTRACT]
    assert changed_files(specs, "HEAD") == []


def test_unknown_ref_is_an_error(repo: Path) -> None:
    with pytest.raises(DiffError, match="unknown ref"):
        load_base_model(repo / "specs", "no-such-ref")
    with pytest.raises(DiffError, match="invalid ref"):
        load_base_model(repo / "specs", "--output=x")


def test_not_a_repository_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(DiffError):
        load_base_model(tmp_path, "HEAD")
