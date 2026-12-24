"""ACC rules from authztools results (spec FR-024 second half, FR-025; research R4).

For each referenced authztools.yaml, lint gets an audit report and maps it to
findings:

- ``auto`` (the CLI default): runs ``authztools config`` (ACC002), then
  ``authztools report`` into a temporary directory, from the repository root
  so report paths are root-relative;
- ``bundle``: reads ``report.json`` from bundles already produced, for example
  by the shared ``authz-check.yml`` workflow. A bundle belongs to a project
  when its recorded schema, policies, and entity snapshot have the sha256 of
  the project's current files, so a stale bundle never counts;
- ``off`` (the library default, used inside translate and test): no report.

Without a report, the policy is not validated (ACC100). With one, each
authztools finding is ACC110, each other reason the verdict fails is ACC120,
and the contract's ODCS roles are matched against the report's effective
access on the Lake Formation target (ACC010 to ACC012).
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from dpspec.authz import AuthzError, load_lakeformation, load_project
from dpspec.findings import Finding, Location, Severity
from dpspec.model.resolve import Contract
from dpspec.translate.helpers import schema_objects

Json = Any
# off: the library default (translate, test); skipped: lint --no-authz.
Mode = Literal["off", "skipped", "auto", "bundle"]
CLI_ENV = (
    "DPSPEC_AUTHZTOOLS"  # command to run authztools, e.g. "uv run --project ../authz authztools"
)
LEVELS = {"error": Severity.ERROR, "warning": Severity.WARNING, "note": Severity.INFO}


@dataclass(frozen=True)
class AuthzOptions:
    """How lint gets authztools results."""

    mode: Mode = "off"
    bundles: tuple[Path, ...] = ()

    @classmethod
    def off(cls) -> AuthzOptions:
        return cls("off")


@dataclass
class Reference:
    """One referenced authztools.yaml: where it is first referenced, and by which contracts."""

    config: Path
    shown: str  # root-relative
    location: Location
    contracts: list[tuple[Contract, Location]] = field(
        default_factory=list[tuple[Contract, Location]]
    )


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _command() -> list[str] | None:
    override = os.environ.get(CLI_ENV)
    if override:
        return shlex.split(override)
    found = shutil.which("authztools")
    return [found] if found else None


def _tail(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1] if lines else "no output"


def check(root: Path, references: list[Reference], options: AuthzOptions) -> list[Finding]:
    findings: list[Finding] = []
    command = _command() if options.mode == "auto" else None
    for reference in references:
        if options.mode == "off":
            findings.append(_not_validated(reference, "authztools was not run (use dpspec lint)"))
            continue
        if options.mode == "skipped":
            findings.append(_not_validated(reference, "authztools was skipped (--no-authz)"))
            continue
        if options.mode == "bundle":
            report = _from_bundles(root, reference, options.bundles)
            if report is None:
                findings.append(
                    _not_validated(reference, "no --authz-bundle matches its current files")
                )
                continue
        else:
            if command is None:
                findings.append(_not_validated(reference, "authztools is not on PATH"))
                continue
            report, failure = _run(root, command, reference)
            if failure is not None:
                findings.append(failure)
                continue
        assert report is not None
        findings += _from_report(root, reference, report)
    return findings


# --- getting a report --------------------------------------------------------


def _run(
    root: Path, command: list[str], reference: Reference
) -> tuple[dict[str, Json] | None, Finding | None]:
    config = [*command, "config", "--config", str(reference.config)]
    done = subprocess.run(config, cwd=root, capture_output=True, text=True, check=False)
    if done.returncode == 2:
        return None, Finding(
            "ACC002",
            Severity.ERROR,
            f"access policy {reference.shown} is not a valid authztools configuration:"
            f" {_tail(done.stderr)}",
            reference.location,
            "Fix the configuration; authztools config --config <file> shows the problem.",
        )
    if done.returncode != 0:
        return None, _not_validated(reference, f"authztools config failed: {_tail(done.stderr)}")
    with tempfile.TemporaryDirectory(prefix="dpspec-authz-") as temp:
        out = Path(temp) / "bundle"
        run = [*command, "report", "--config", str(reference.config), "--out", str(out)]
        done = subprocess.run(run, cwd=root, capture_output=True, text=True, check=False)
        if done.returncode == 3:
            reason = (
                "the authztools toolchain is missing or not the pinned version:"
                f" {_tail(done.stderr)}"
            )
            return None, _not_validated(reference, reason)
        path = out / "report.json"
        if done.returncode == 2 or not path.is_file():
            # authztools 0.1.1 exits 1 without a report when a target config is refused.
            return None, Finding(
                "ACC101",
                Severity.ERROR,
                f"authztools refused access policy {reference.shown}"
                f" (exit {done.returncode}): {_tail(done.stderr or done.stdout)}",
                reference.location,
                "Run authztools report --config <file> --out <dir> to see the error.",
            )
        try:
            return _dict(json.loads(path.read_text(encoding="utf-8"))), None
        except (OSError, json.JSONDecodeError) as error:
            return None, _not_validated(reference, f"cannot read report.json: {error}")


def _sha256(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Report input roles that are derived output (the target's plans), not sources.
DERIVED_ROLES = frozenset({"target-plan"})


def _from_bundles(
    root: Path, reference: Reference, bundles: tuple[Path, ...]
) -> dict[str, Json] | None:
    """The first bundle whose report was made from the project's current files.

    Every source file the report records must still have its recorded digest,
    and the files dpspec knows the verdict depends on must be recorded.
    """
    try:
        project = load_project(reference.config)
    except AuthzError:
        return None
    wanted: dict[str, set[str | None]] = {
        "source-schema": {_sha256(project.schema)},
        "source-policy": {_sha256(project.policies)},
        "entity-snapshot": {_sha256(project.entities)},
    }
    if project.invariants is not None:
        wanted["invariants"] = {_sha256(project.invariants)} | {
            _sha256(e) for e in project.envelopes()
        }
    if any(t.config is not None for t in project.targets):
        wanted["platform-model"] = {_sha256(t.config) for t in project.targets if t.config}
    if any(None in digests for digests in wanted.values()):
        return None
    for bundle in bundles:
        path = bundle / "report.json" if bundle.is_dir() else bundle
        try:
            report = _dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        recorded: dict[str, set[str]] = {}
        current = True
        for item in _list(report.get("inputs")):
            entry = _dict(item)
            role, digest = str(entry.get("role")), str(entry.get("sha256"))
            recorded.setdefault(role, set()).add(digest)
            if role not in DERIVED_ROLES and not _unchanged(
                root, reference.config.parent, entry.get("path"), digest
            ):
                current = False
        if current and all(
            digests <= recorded.get(role, set()) for role, digests in wanted.items()
        ):
            return report
    return None


def _unchanged(root: Path, base: Path, recorded: Json, digest: str) -> bool:
    """Whether a recorded source path still has its digest.

    authztools records paths relative to the directory it ran in, so try the
    project directory and the repository root.
    """
    if not isinstance(recorded, str):
        return False
    return any(_sha256(b / recorded) == digest for b in (base, root))


# --- mapping a report ----------------------------------------------------------


def _not_validated(reference: Reference, reason: str) -> Finding:
    return Finding(
        "ACC100",
        Severity.WARNING,
        f"access policy {reference.shown} was not validated: {reason}",
        reference.location,
        "Run dpspec lint with authztools and its toolchain installed, or pass the bundle of"
        " authztools report with --authz-bundle.",
    )


def _location(root: Path, reference: Reference, raw: Json) -> tuple[Location, str]:
    """A finding's location in the repository, or the reference with the path in the message."""
    loc = _dict(raw)
    path = loc.get("path")
    if not isinstance(path, str):
        return reference.location, ""
    line = loc.get("start_line")
    line = line if isinstance(line, int) else 1
    for base in (root, reference.config.parent):
        candidate = (base / path).resolve()
        if candidate.is_relative_to(root.resolve()) and candidate.is_file():
            return Location(candidate.relative_to(root.resolve()).as_posix(), "", line, 1), ""
    return reference.location, f" ({path}:{line})"


def _from_report(root: Path, reference: Reference, report: dict[str, Json]) -> list[Finding]:
    findings: list[Finding] = []
    for raw in _list(report.get("findings")):
        item = _dict(raw)
        where, suffix = _location(root, reference, item.get("location"))
        target = item.get("target")
        on = f" [target {target}]" if isinstance(target, str) else ""
        findings.append(
            Finding(
                "ACC110",
                LEVELS.get(str(item.get("level")), Severity.ERROR),
                f"authztools {item.get('rule_id')}{on}: {item.get('message')}{suffix}",
                where,
                "Fix the policy; authztools report explains each finding.",
            )
        )
    for raw in _list(_dict(report.get("verdict")).get("reasons")):
        reason = _dict(raw)
        code = reason.get("code")
        if code == "error-finding":
            continue  # already an ACC110 error
        detail = reason.get("detail")
        findings.append(
            Finding(
                "ACC120",
                Severity.ERROR,
                f"authztools verdict for access policy {reference.shown} fails: {code}"
                f" {reason.get('ref')}" + (f" ({detail})" if isinstance(detail, str) else ""),
                reference.location,
                "authztools explain --bundle <dir> --counterexample <id> replays a violated"
                " property.",
            )
        )
    findings += _roles(reference, report)
    return findings


def _is_table(resource: str, table_type: str, names: list[str]) -> bool:
    """Whether a Cedar resource uid names one of the contract's tables (id ends in .<name>)."""
    prefix = f'{table_type}::"'
    if not resource.startswith(prefix):
        return False
    eid = resource[len(prefix) : -1]
    return any(eid == n or eid.endswith("." + n) for n in names)


def _roles(reference: Reference, report: dict[str, Json]) -> list[Finding]:
    """ACC010-ACC012: contract roles against effective access on the Lake Formation target."""
    try:
        target = load_project(reference.config).lakeformation()
        lakeformation = load_lakeformation(target) if target is not None else None
    except AuthzError:
        return []  # ACC020 reports an unreadable project
    if lakeformation is None:
        return []
    effective = _dict(report.get("effective_access"))
    principals = _list(effective.get("principals"))
    if not principals and str(effective.get("basis", "")).startswith("not computed"):
        return [
            Finding(
                "ACC100",
                Severity.INFO,
                f"contract roles were not matched against access policy {reference.shown}:"
                " its report has no effective access (effective_access: false)",
                reference.location,
                None,
            )
        ]
    # principal id -> resource -> actions, for the target's principal type
    prefix = f'{lakeformation.principal_type}::"'
    granted: dict[str, dict[str, set[str]]] = {}
    for raw in principals:
        entry = _dict(raw)
        principal = str(entry.get("principal", ""))
        if not principal.startswith(prefix):
            continue
        resources = granted.setdefault(principal[len(prefix) : -1], {})
        for grant in _list(entry.get("grants")):
            g = _dict(grant)
            actions = {str(_dict(a).get("action")) for a in _list(g.get("actions"))}
            resources.setdefault(str(g.get("resource")), set()).update(actions)
    findings: list[Finding] = []
    for contract, where in reference.contracts:
        names = [
            str(o.data.get("physicalName") or o.name)
            for o in schema_objects(contract)
            if o.is_table()
        ]
        if not names:
            continue  # no Lake Formation tables, for example an API contract
        table_type = lakeformation.table_type

        declared: set[str] = set()
        for index, raw in enumerate(_list(_dict(contract.document.data).get("roles"))):
            role = _dict(raw)
            name, access = role.get("role"), role.get("access")
            if not isinstance(name, str):
                continue
            declared.add(name)
            at = contract.document.location(f"/roles/{index}")
            if not isinstance(access, str) or access not in lakeformation.permissions:
                findings.append(
                    Finding(
                        "ACC012",
                        Severity.WARNING,
                        f"role {name} has access {access!r}, which is not an action of target"
                        f" {lakeformation.target} in access policy {reference.shown}"
                        f" (actions: {', '.join(lakeformation.permissions) or 'none'})",
                        at,
                        "Use an ODCS access value that the target's permissions map.",
                    )
                )
                continue
            covered = any(
                access in actions
                for resource, actions in granted.get(name, {}).items()
                if _is_table(resource, table_type, names)
            )
            if not covered:
                findings.append(
                    Finding(
                        "ACC010",
                        Severity.ERROR,
                        f"role {name} is not granted {access} on any table of contract"
                        f" {contract.id} by access policy {reference.shown}",
                        at,
                        f'Add principal {lakeformation.principal_type}::"{name}" to the policy'
                        " snapshot and a rule that grants it, or correct the role.",
                    )
                )
        for principal, resources in sorted(granted.items()):
            if principal in declared:
                continue
            tables = sorted(
                r for r, actions in resources.items() if actions and _is_table(r, table_type, names)
            )
            if tables:
                findings.append(
                    Finding(
                        "ACC011",
                        Severity.WARNING,
                        f"principal {principal} has access to {', '.join(tables)} through access"
                        f" policy {reference.shown}, but is not a role of contract {contract.id}",
                        where,
                        "Declare the role in the contract, or remove its access from the policy.",
                    )
                )
    return findings


__all__ = ["CLI_ENV", "AuthzOptions", "Reference", "check"]
