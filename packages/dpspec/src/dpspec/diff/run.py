"""Run diff: load both sides, compare, and apply the configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from dpspec.config import Config, Suppression, load_config
from dpspec.diff.base import changed_files, load_base_model
from dpspec.diff.compare import compare
from dpspec.findings import Finding, sort_findings
from dpspec.lint import apply_config
from dpspec.model.resolve import load_model
from dpspec.rules import registry


@dataclass
class DiffResult:
    base: str
    commit: str
    changed: list[str]  # specification files changed since the base, relative to the root
    config: Config
    findings: list[Finding]
    suppressed: list[tuple[Finding, Suppression]] = field(
        default_factory=list[tuple[Finding, Suppression]]
    )

    def failed(self) -> bool:
        return any(f.severity.rank >= self.config.fail_on.rank for f in self.findings)


def diff(root: Path, base: str) -> DiffResult:
    """Compare the specification under ``root`` with its state at git ref ``base``.

    Loader and resolver findings are left to lint; diff reports only CMP and
    configuration findings. Raises DiffError when the base cannot be loaded.
    """
    config, findings = load_config(root)
    before = load_base_model(root, base)
    after, _ = load_model(root)
    findings += compare(before.model, after)
    unknown = {f.rule_id for f in findings} - {r.id for r in registry.all_rules()}
    if unknown:
        raise RuntimeError(f"unregistered rule ids: {sorted(unknown)}")
    active, suppressed = apply_config(findings, config)
    return DiffResult(
        base, before.commit, changed_files(root, base), config, sort_findings(active), suppressed
    )


__all__ = ["DiffResult", "diff"]
