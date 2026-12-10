"""Mutation suite: each fault is caught by exactly the intended rules (spec SC-010)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from dpspec.lint import lint
from dpspec.rules import registry

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
SUITE: dict[str, Any] = yaml.safe_load((Path(__file__).parent / "cases.yaml").read_text("utf-8"))
CASES: list[dict[str, Any]] = SUITE["cases"]


def apply(root: Path, op: dict[str, Any]) -> None:
    ((kind, args),) = op.items()
    if kind == "replace":
        path = root / args["file"]
        text = path.read_text(encoding="utf-8")
        assert args["old"] in text, f"{args['old']!r} not found in {args['file']}"
        path.write_text(text.replace(args["old"], args["new"], 1), encoding="utf-8")
    elif kind == "append":
        path = root / args["file"]
        path.write_text(path.read_text(encoding="utf-8") + args["text"], encoding="utf-8")
    elif kind == "write":
        path = root / args["file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args["text"], encoding="utf-8")
    elif kind == "delete":
        path = root / args["path"]
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    elif kind == "copy":
        shutil.copy(root / args["from"], root / args["to"])
    else:
        raise AssertionError(f"unknown operation {kind}")


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_mutation_is_caught_by_exactly_the_intended_rules(
    case: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DPSPEC_CACHE_DIR", str(tmp_path / "empty-cache"))
    root = tmp_path / "repo"
    shutil.copytree(EXAMPLES, root)
    for op in case["ops"]:
        apply(root, op)
    result = lint(root)
    if "ACC100" not in case["expect"]:
        # The examples reference access policies, and authorization-sdlc-tools is not
        # available, so ACC100 is always reported. Cases ignore it unless they expect it.
        result.findings = [f for f in result.findings if f.rule_id != "ACC100"]
    found = {f.rule_id for f in result.findings}
    assert found == set(case["expect"]), [
        (f.rule_id, f.location.file if f.location else None, f.message) for f in result.findings
    ]
    assert result.failed() is case.get("fails", True)
    for finding in result.findings:
        assert finding.location is not None and finding.location.line, finding


def test_every_registered_rule_is_covered() -> None:
    covered = {rule for case in CASES for rule in case["expect"]} | set(SUITE["not_covered"])
    # Compatibility and translation rules come from diff and translate, not lint; they are
    # covered by tests/unit/test_diff.py, test_translate.py, and test_fixture_tests.py.
    other_commands = {registry.Family.CMP, registry.Family.TRN, registry.Family.TST}
    registered = {
        r.id for r in registry.all_rules() if not r.retired and r.family not in other_commands
    }
    assert registered - covered == set()
    assert covered - registered == set()
