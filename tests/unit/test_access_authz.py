"""ACC002, ACC010-012, ACC100-120: authztools results in lint (FR-024, FR-025; research R4).

No toolchain is needed: the auto mode runs a fake authztools through
DPSPEC_AUTHZTOOLS, and bundles are report.json files built from the
example's current files.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from dpspec.findings import Finding, Severity
from dpspec.lint import lint
from dpspec.rules.access_authz import CLI_ENV, AuthzOptions

from .conftest import EXAMPLES

POLICY = "master-data/policies/customer-360"
CONTRACT = "master-data/contracts/customer-360.odcs.yaml"
COMPONENT = "master-data/components/customer-access.component.yaml"
TABLES = (
    "consumption.customers",
    "consumption.customer_source_ids",
    "consumption.customer_consents",
)

# Every source file of the example project, as authztools report records it.
INPUTS = (
    ("schema.cedarschema", "source-schema"),
    ("policies.cedar", "source-policy"),
    ("entities.json", "entity-snapshot"),
    ("invariants.yaml", "invariants"),
    ("envelopes/I1_clearance_table.cedar", "invariants"),
    ("envelopes/I1_clearance_column.cedar", "invariants"),
    ("envelopes/I1_clearance_row.cedar", "invariants"),
    ("targets/lakeformation.yaml", "platform-model"),
)

FAKE = """
import os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
if args[0] == "config":
    sys.stderr.write(os.environ.get("FAKE_CONFIG_ERR", ""))
    sys.exit(int(os.environ.get("FAKE_CONFIG_EXIT", "0")))
out = Path(args[args.index("--out") + 1])
report = os.environ.get("FAKE_REPORT_JSON")
if report:
    out.mkdir(parents=True)
    shutil.copy(report, out / "report.json")
sys.stderr.write(os.environ.get("FAKE_REPORT_ERR", ""))
sys.exit(int(os.environ.get("FAKE_REPORT_EXIT", "0")))
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(EXAMPLES, target)
    return target


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "fake_authztools.py"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setenv(CLI_ENV, f"{sys.executable} {script}")
    return script


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report(
    repo: Path,
    *,
    principals: dict[str, list[str]] | None = None,
    findings: list[dict[str, Any]] | None = None,
    reasons: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A report.json for the example's current files. principals: id -> actions on every table."""
    policy = repo / POLICY
    if principals is None:
        principals = {"customer-360-reader": ["describe", "read"]}
    return {
        "inputs": [
            {"path": f"{POLICY}/{name}", "role": role, "sha256": sha(policy / name)}
            for name, role in INPUTS
        ],
        "verdict": {"status": "fail" if reasons else "pass", "reasons": reasons or []},
        "findings": findings or [],
        "effective_access": {
            "basis": "every principal x every resource",
            "principals": [
                {
                    "principal": f'User::"{p}"',
                    "grants": [
                        {
                            "resource": f'Table::"{t}"',
                            "resource_type": "Table",
                            "actions": [{"action": a, "by": ["C1.table"]} for a in actions],
                        }
                        for t in TABLES
                    ],
                }
                for p, actions in principals.items()
            ],
        },
    }


def bundle(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "bundle"
    path.mkdir(exist_ok=True)
    (path / "report.json").write_text(json.dumps(data), encoding="utf-8")
    return path


def acc(repo: Path, options: AuthzOptions) -> list[Finding]:
    return [f for f in lint(repo, authz=options).findings if f.rule_id.startswith("ACC")]


def ids(findings: list[Finding]) -> list[str]:
    return sorted(f.rule_id for f in findings)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# --- getting a report ------------------------------------------------------------


def test_library_default_runs_nothing_and_reports_acc100(repo: Path) -> None:
    [finding] = acc(repo, AuthzOptions.off())
    assert finding.rule_id == "ACC100" and "authztools was not run" in finding.message
    assert finding.location is not None and finding.location.file == COMPONENT


def test_no_authz_says_it_was_skipped(repo: Path) -> None:
    [finding] = acc(repo, AuthzOptions("skipped"))
    assert finding.rule_id == "ACC100" and "skipped (--no-authz)" in finding.message


def test_missing_cli_is_acc100(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CLI_ENV, raising=False)
    monkeypatch.setenv("PATH", "")
    [finding] = acc(repo, AuthzOptions("auto"))
    assert finding.rule_id == "ACC100" and "not on PATH" in finding.message


def test_passing_report_has_no_findings(
    repo: Path, fake: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_REPORT_JSON", str(bundle(tmp_path, report(repo)) / "report.json"))
    assert acc(repo, AuthzOptions("auto")) == []


def test_invalid_configuration_is_acc002(
    repo: Path, fake: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CONFIG_EXIT", "2")
    monkeypatch.setenv("FAKE_CONFIG_ERR", "authztools: targets.aws-lf: unknown kind\n")
    [finding] = acc(repo, AuthzOptions("auto"))
    assert finding.rule_id == "ACC002" and "unknown kind" in finding.message


def test_toolchain_mismatch_is_acc100(
    repo: Path, fake: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_REPORT_EXIT", "3")
    monkeypatch.setenv("FAKE_REPORT_ERR", "authztools: cedar not found\n")
    [finding] = acc(repo, AuthzOptions("auto"))
    assert finding.rule_id == "ACC100" and "cedar not found" in finding.message


@pytest.mark.parametrize("code", ["2", "1"])  # 1: authztools 0.1.1 crashing on a refused target
def test_refused_run_without_report_is_acc101(
    repo: Path, fake: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    monkeypatch.setenv("FAKE_REPORT_EXIT", code)
    monkeypatch.setenv("FAKE_REPORT_ERR", "LakeFormationError: tag x needs default\n")
    [finding] = acc(repo, AuthzOptions("auto"))
    assert finding.rule_id == "ACC101" and "needs default" in finding.message


def test_current_bundle_is_used(repo: Path, tmp_path: Path) -> None:
    assert acc(repo, AuthzOptions("bundle", (bundle(tmp_path, report(repo)),))) == []


def test_stale_bundle_is_not_used(repo: Path, tmp_path: Path) -> None:
    path = bundle(tmp_path, report(repo))
    (repo / POLICY / "policies.cedar").write_text("// changed\n", encoding="utf-8")
    [finding] = acc(repo, AuthzOptions("bundle", (path,)))
    assert finding.rule_id == "ACC100" and "no --authz-bundle matches" in finding.message


@pytest.mark.parametrize(
    "name",
    ["invariants.yaml", "envelopes/I1_clearance_row.cedar", "targets/lakeformation.yaml"],
)
def test_bundle_is_stale_when_any_source_changes(repo: Path, tmp_path: Path, name: str) -> None:
    path = bundle(tmp_path, report(repo))
    with (repo / POLICY / name).open("a", encoding="utf-8") as f:
        f.write("\n# changed\n")
    [finding] = acc(repo, AuthzOptions("bundle", (path,)))
    assert finding.rule_id == "ACC100" and "no --authz-bundle matches" in finding.message


def test_bundle_without_the_invariants_is_not_used(repo: Path, tmp_path: Path) -> None:
    data = report(repo)
    data["inputs"] = [i for i in data["inputs"] if i["role"] != "invariants"]
    [finding] = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))
    assert finding.rule_id == "ACC100" and "no --authz-bundle matches" in finding.message


def test_bundle_paths_may_be_relative_to_the_project(repo: Path, tmp_path: Path) -> None:
    data = report(repo)
    for item in data["inputs"]:
        item["path"] = item["path"].removeprefix(f"{POLICY}/")
    data["inputs"].append(
        {"path": "plans/aws-lf/lf-plan.json", "role": "target-plan", "sha256": "0" * 64}
    )
    assert acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),))) == []


# --- mapping a report --------------------------------------------------------------


def test_findings_keep_their_level_and_location(repo: Path, tmp_path: Path) -> None:
    data = report(
        repo,
        findings=[
            {
                "id": "f1",
                "rule_id": "L3",
                "level": "error",
                "message": "open action",
                "location": {"path": f"{POLICY}/policies.cedar", "start_line": 5},
            },
            {"id": "f2", "rule_id": "L7", "level": "warning", "message": "wide like"},
            {"id": "f3", "rule_id": "DW-SESSION-1", "level": "note", "message": "session"},
        ],
        reasons=[{"code": "error-finding", "ref": "f1"}],
    )
    findings = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))
    assert ids(findings) == ["ACC110", "ACC110", "ACC110"]
    located = next(f for f in findings if "L3" in f.message)
    assert located.location is not None
    assert (located.location.file, located.location.line) == (f"{POLICY}/policies.cedar", 5)
    assert located.message.startswith("authztools L3: ")
    assert {f.severity for f in findings} == {Severity.ERROR, Severity.WARNING, Severity.INFO}
    assert "ACC120" not in ids(findings)  # the error-finding reason is the ACC110 itself


def test_failed_verdict_is_acc120(repo: Path, tmp_path: Path) -> None:
    data = report(repo, reasons=[{"code": "property-violated", "ref": "I1", "detail": "cx-I1-1"}])
    [finding] = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))
    assert finding.rule_id == "ACC120"
    assert "property-violated I1 (cx-I1-1)" in finding.message


# --- role match ------------------------------------------------------------------------


def test_uncovered_role_is_acc010_and_extra_principal_is_acc011(repo: Path, tmp_path: Path) -> None:
    data = report(repo, principals={"someone-else": ["read"]})
    findings = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))
    assert ids(findings) == ["ACC010", "ACC011"]
    assert all(f.location is not None and f.location.file == CONTRACT for f in findings)


def test_role_without_its_access_level_is_acc010(repo: Path, tmp_path: Path) -> None:
    data = report(repo, principals={"customer-360-reader": ["describe"]})
    assert ids(acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))) == ["ACC010"]


def test_unmapped_access_level_is_acc012(repo: Path, tmp_path: Path) -> None:
    edit(
        repo / CONTRACT,
        "    access: read\n    description: Teams",
        "    access: own\n    description: Teams",
    )
    findings = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, report(repo)),)))
    assert ids(findings) == ["ACC012"]  # still a declared role, so its principal is not ACC011


def test_api_contract_roles_are_not_matched(repo: Path, tmp_path: Path) -> None:
    # customer-360-restricted is document-shaped: its role never reaches Lake Formation.
    findings = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, report(repo)),)))
    assert not any("customer-360-contact-reader" in f.message for f in findings)


def test_report_without_effective_access_is_an_info(repo: Path, tmp_path: Path) -> None:
    data = report(repo)
    data["effective_access"] = {"basis": "not computed (effective_access: false)", "principals": []}
    [finding] = acc(repo, AuthzOptions("bundle", (bundle(tmp_path, data),)))
    assert (finding.rule_id, finding.severity) == ("ACC100", Severity.INFO)
