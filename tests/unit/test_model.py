"""Loader positions, product discovery, reference resolution, and the git cache."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from dpspec.findings import Finding
from dpspec.model.loader import load_products
from dpspec.model.refs import GitRefError, fetch, lookup, parse_git_ref
from dpspec.model.resolve import CONTRACT_SOURCE_PROPERTY, load_model
from dpspec.model.yamldoc import YamlLoadError, load_yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
CUSTOMER_360 = "5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02"


def rules(findings: list[Finding]) -> list[str]:
    return sorted(f.rule_id for f in findings)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A copy of the examples to break."""
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) >= 1, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# --- YAML positions -------------------------------------------------------


def test_positions_are_one_based_line_and_column(tmp_path: Path) -> None:
    file = tmp_path / "doc.yaml"
    file.write_text("a: 1\nlist:\n  - name: x\n    value: 2\n", encoding="utf-8")
    doc = load_yaml(file, "doc.yaml")
    assert doc.data == {"a": 1, "list": [{"name": "x", "value": 2}]}
    assert doc.positions["/a"] == (1, 1)
    assert doc.positions["/list/0"] == (3, 5)
    assert doc.positions["/list/0/value"] == (4, 5)
    assert doc.location("/list/0/value/missing").line == 4  # nearest ancestor


def test_scalars_are_builtin_types(tmp_path: Path) -> None:
    file = tmp_path / "doc.yaml"
    file.write_text("b: true\ni: 3\nf: 1.5\nd: 2026-12-09\nyes_is_text: yes\n", encoding="utf-8")
    data = load_yaml(file, "doc.yaml").data
    assert data == {"b": True, "i": 3, "f": 1.5, "d": "2026-12-09", "yes_is_text": "yes"}
    assert [type(data[k]) for k in ("b", "i", "f", "d")] == [bool, int, float, str]


def test_duplicate_keys_are_rejected(tmp_path: Path) -> None:
    file = tmp_path / "doc.yaml"
    file.write_text("a: 1\na: 2\n", encoding="utf-8")
    with pytest.raises(YamlLoadError):
        load_yaml(file, "doc.yaml")


def test_syntax_error_has_position(tmp_path: Path) -> None:
    file = tmp_path / "doc.yaml"
    file.write_text("a: 1\nb: [unclosed\n", encoding="utf-8")
    with pytest.raises(YamlLoadError) as error:
        load_yaml(file, "doc.yaml")
    assert error.value.line is not None


# --- Discovery and resolution of the examples ------------------------------


def test_examples_resolve_without_findings() -> None:
    model, findings = load_model(EXAMPLES)
    assert findings == []
    assert len(model.products) == 7
    assert len(model.contracts) == 10
    for product in model.products:
        for port in product.ports:
            if port.contract_id:
                assert port.contract is not None, (product.directory, port.name)
    consumers = {(d.consumer, d.producer) for d in model.dependencies}
    assert ("analytical", "master-data") in consumers
    assert all(d.producer is not None for d in model.dependencies)


def test_invalid_yaml_is_sch001(repo: Path) -> None:
    (repo / "analytical/contracts/broken.odcs.yaml").write_text("a: [\n", encoding="utf-8")
    _, findings = load_products(repo)
    assert rules(findings) == ["SCH001"]
    assert findings[0].location and findings[0].location.file.endswith("broken.odcs.yaml")


def test_missing_business_document_is_ref001(repo: Path) -> None:
    (repo / "analytical/product.odpi.yaml").unlink()
    _, findings = load_model(repo)
    assert "REF001" in rules(findings)


def test_duplicate_product_id_is_ref002(repo: Path) -> None:
    source = (repo / "analytical/product.bitol.yaml").read_text(encoding="utf-8")
    product_id = next(
        line.split(":", 1)[1].strip() for line in source.splitlines() if line.startswith("id:")
    )
    edit(repo / "operational/product.bitol.yaml", "\nid: ", f"\nid: {product_id}\nold_id: ")
    _, findings = load_model(repo)
    assert "REF002" in rules(findings)


def test_duplicate_contract_id_is_ref003(repo: Path) -> None:
    shutil.copy(
        repo / "master-data/contracts/customer-360.odcs.yaml",
        repo / "analytical/contracts/copy.odcs.yaml",
    )
    _, findings = load_model(repo)
    assert "REF003" in rules(findings)


def test_output_port_with_unknown_contract_is_ref004(repo: Path) -> None:
    edit(
        repo / "master-data/product.bitol.yaml",
        CUSTOMER_360,
        "00000000-0000-0000-0000-000000000000",
    )
    _, findings = load_model(repo)
    found = [f for f in findings if f.rule_id == "REF004"]
    assert found and found[0].location and found[0].location.line
    assert found[0].location.pointer.endswith("/contractId")


def test_output_port_with_another_products_contract_is_ref005(repo: Path) -> None:
    path = repo / "analytical/product.bitol.yaml"
    text = path.read_text(encoding="utf-8")
    head, _, tail = text.partition("outputPorts:")
    tail = tail.replace(
        "contractId: 5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a04", f"contractId: {CUSTOMER_360}", 1
    )
    path.write_text(head + "outputPorts:" + tail, encoding="utf-8")
    _, findings = load_model(repo)
    assert "REF005" in rules(findings)


def test_input_port_from_unknown_repository_is_ref006(repo: Path) -> None:
    shutil.rmtree(repo / "master-data")
    _, findings = load_model(repo)
    assert "REF006" in rules(findings)


def _point_input_at_source(repo: Path, source: str) -> None:
    shutil.rmtree(repo / "master-data")
    edit(
        repo / "analytical/product.bitol.yaml",
        f"contractId: {CUSTOMER_360}\n",
        f"contractId: {CUSTOMER_360}\n    customProperties:\n"
        f"      - property: {CONTRACT_SOURCE_PROPERTY}\n        value: {source}\n",
    )


def test_source_that_is_not_a_git_reference_is_ref007(repo: Path) -> None:
    _point_input_at_source(repo, "https://example.com/contract.yaml")
    _, findings = load_model(repo)
    assert "REF007" in rules(findings)


def test_unfetched_source_is_ref008(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    _point_input_at_source(repo, "git+https://example.com/org/repo@v1.0.0#c.odcs.yaml")
    _, findings = load_model(repo)
    assert "REF008" in rules(findings)


def test_unknown_odpi_contract_profile_is_ref010(repo: Path) -> None:
    edit(
        repo / "analytical/product.odpi.yaml",
        "id: 5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a04",
        "id: 00000000-0000-0000-0000-000000000000",
    )
    _, findings = load_model(repo)
    assert "REF010" in rules(findings)


def test_dangling_odpi_ref_is_ref011(repo: Path) -> None:
    edit(repo / "analytical/product.odpi.yaml", "'#/product/contract/default'", "'#/product/nope'")
    _, findings = load_model(repo)
    assert "REF011" in rules(findings)


# --- Git references ---------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "https://example.com/repo@v1#c.yaml",  # no git+ prefix
        "git+ftp://example.com/repo@v1#c.yaml",  # transport
        "git+https://example.com/repo#c.yaml",  # no ref
        "git+https://example.com/repo@v1",  # no path
        "git+https://example.com/repo@v1#../c.yaml",  # escapes the repository
    ],
)
def test_malformed_git_refs_are_rejected(value: str) -> None:
    with pytest.raises(GitRefError):
        parse_git_ref(value)


def test_git_ref_parts() -> None:
    ref = parse_git_ref("git+ssh://git@example.com/org/repo.git@v2.1.0#contracts/c.odcs.yaml")
    assert ref.repository == "ssh://git@example.com/org/repo.git"
    assert ref.ref == "v2.1.0"
    assert ref.path == "contracts/c.odcs.yaml"


GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "PATH": os.environ.get("PATH", ""),
}


def git(*args: str, cwd: Path) -> str:
    """Run git isolated from the user's configuration (signing, hooks, identity)."""
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=GIT_ENV
    ).stdout.strip()


@pytest.fixture
def producer(tmp_path: Path) -> Path:
    """A local producer repository with a tag, a branch, and a contract."""
    work = tmp_path / "producer"
    (work / "contracts").mkdir(parents=True)
    shutil.copy(
        EXAMPLES / "master-data/contracts/customer-360.odcs.yaml",
        work / "contracts/customer-360.odcs.yaml",
    )
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "contract", cwd=work)
    git("tag", "v3.0.0", cwd=work)
    git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=work)
    return work


def test_fetch_tag_and_resolve_offline(
    repo: Path, producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    source = f"git+file://{producer}@v3.0.0#contracts/customer-360.odcs.yaml"
    cached = fetch(parse_git_ref(source))
    assert cached.kind == "tag" and cached.file.is_file()
    assert lookup(parse_git_ref(source)) == cached
    _point_input_at_source(repo, source)
    model, findings = load_model(repo)
    # Other consumers of the removed product still report REF006; analytical does not.
    assert [f for f in findings if f.location and f.location.file.startswith("analytical/")] == []
    analytical = model.product("analytical")
    assert analytical is not None
    port = next(p for p in analytical.ports if p.contract_id == CUSTOMER_360)
    assert port.contract is not None and port.contract.owner is None
    assert any(d.source == source for d in model.dependencies)


def test_fetch_commit(producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    commit = git("rev-parse", "HEAD", cwd=producer)
    cached = fetch(
        parse_git_ref(f"git+file://{producer}@{commit}#contracts/customer-360.odcs.yaml")
    )
    assert cached.kind == "commit" and cached.commit == commit


def test_fetch_refuses_branch(
    producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    with pytest.raises(GitRefError, match="branch"):
        fetch(parse_git_ref(f"git+file://{producer}@main#contracts/customer-360.odcs.yaml"))
    assert not (tmp_path / "cache/repos").exists() or not any(
        (tmp_path / "cache/repos").rglob("meta.json")
    )


def test_fetched_contract_with_wrong_id_is_ref009(
    repo: Path, producer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "cache"))
    source = f"git+file://{producer}@v3.0.0#contracts/customer-360.odcs.yaml"
    fetch(parse_git_ref(source))
    shutil.rmtree(repo / "master-data")
    edit(
        repo / "analytical/product.bitol.yaml",
        f"contractId: {CUSTOMER_360}\n",
        "contractId: 00000000-0000-0000-0000-000000000000\n    customProperties:\n"
        f"      - property: {CONTRACT_SOURCE_PROPERTY}\n        value: {source}\n",
    )
    _, findings = load_model(repo)
    assert "REF009" in rules(findings)
