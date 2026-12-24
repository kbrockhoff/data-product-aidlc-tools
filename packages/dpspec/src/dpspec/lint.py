"""Run every lint rule over a repository (spec FR-016 to FR-023)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from dpspec.config import Config, Suppression, load_config
from dpspec.findings import Finding, Severity, sort_findings
from dpspec.model.loader import ProductFiles, load_products
from dpspec.model.refs import GitRefError, fetch, is_git_ref, parse_git_ref
from dpspec.model.resolve import Model, contract_source, resolve
from dpspec.rules import access, components, cycles, layers, neutrality, policy, registry, schema
from dpspec.rules.access_authz import AuthzOptions


@dataclass
class LintResult:
    model: Model
    config: Config
    findings: list[Finding]
    suppressed: list[tuple[Finding, Suppression]] = field(
        default_factory=list[tuple[Finding, Suppression]]
    )

    def failed(self) -> bool:
        """True when a finding is at or above the configured threshold."""
        return any(f.severity.rank >= self.config.fail_on.rank for f in self.findings)


def apply_config(
    findings: list[Finding], config: Config
) -> tuple[list[Finding], list[tuple[Finding, Suppression]]]:
    active: list[Finding] = []
    suppressed: list[tuple[Finding, Suppression]] = []
    for finding in findings:
        if finding.rule_id in config.severities:
            severity = config.severities[finding.rule_id]
            if severity is None:
                continue
            finding = replace(finding, severity=severity)
        match = next((s for s in config.suppressions if s.matches(finding)), None)
        if match is not None and not finding.rule_id.startswith("CFG"):
            suppressed.append((finding, match))
        else:
            active.append(finding)
    return active, suppressed


def fetch_sources(files: list[ProductFiles]) -> list[Finding]:
    """Fetch every pinned contract source into the cache (``lint --fetch``).

    This is the only network access lint makes. A source that cannot be
    fetched, including one that names a branch, is reported as REF007.
    """
    findings: list[Finding] = []
    done: set[str] = set()
    for product in files:
        doc = product.bitol
        data: Any = doc.data if doc is not None else None
        if doc is None or not isinstance(data, dict):
            continue
        raw_ports: Any = cast(dict[str, Any], data).get("inputPorts")
        ports = cast(list[Any], raw_ports) if isinstance(raw_ports, list) else []
        for index, port in enumerate(ports):
            source = contract_source(cast(dict[str, Any], port)) if isinstance(port, dict) else None
            if source is None or not is_git_ref(source) or source in done:
                continue
            done.add(source)
            try:
                fetch(parse_git_ref(source))
            except GitRefError as error:
                findings.append(
                    Finding(
                        "REF007",
                        Severity.ERROR,
                        f"cannot fetch {source}: {error}",
                        doc.location(f"/inputPorts/{index}/customProperties"),
                        "Pin an existing tag or 40-character commit that you can read.",
                    )
                )
    return findings


def lint(root: Path, *, fetch_refs: bool = False, authz: AuthzOptions | None = None) -> LintResult:
    """Lint every product under ``root`` with the configuration in ``root``.

    ``authz`` says how to get authztools results; the default runs nothing (ACC100).
    """
    config, findings = load_config(root)
    files, load_findings = load_products(root)
    if fetch_refs:
        findings += fetch_sources(files)
    model, resolve_findings = resolve(files, root)
    findings += load_findings + resolve_findings
    findings += schema.check(files)
    findings += cycles.check(model)
    findings += components.check(model)
    findings += access.check(model, authz)
    findings += layers.check(model)
    findings += policy.check(model)
    findings += neutrality.check(files)
    unknown = {f.rule_id for f in findings} - {r.id for r in registry.all_rules()}
    if unknown:
        raise RuntimeError(f"unregistered rule ids: {sorted(unknown)}")
    active, suppressed = apply_config(findings, config)
    return LintResult(model, config, sort_findings(active), suppressed)
