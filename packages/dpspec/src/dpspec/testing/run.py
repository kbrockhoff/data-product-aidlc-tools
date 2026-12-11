"""The test command's levels (spec FR-050): fixture, translation, and live."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from dpspec.config import Config, Suppression
from dpspec.findings import Finding, Severity, sort_findings
from dpspec.lint import apply_config, lint
from dpspec.rules import registry
from dpspec.testing.fixture import Runner, run_fixtures


class Level(StrEnum):
    FIXTURE = "fixture"
    TRANSLATION = "translation"
    LIVE = "live"


@dataclass
class TestResult:
    config: Config
    findings: list[Finding]
    ran: int  # contracts or output directories tested
    suppressed: list[tuple[Finding, Suppression]] = field(
        default_factory=list[tuple[Finding, Suppression]]
    )
    products: set[str] | None = None  # product directories selected, None for all

    def failed(self) -> bool:
        return any(f.severity.rank >= self.config.fail_on.rank for f in self.findings)


def run_tests(
    root: Path,
    level: Level,
    *,
    runner: Runner | None = None,
    products: set[str] | None = None,
    affected_since: str | None = None,
) -> TestResult:
    """Run one test level. Lint errors stop the run, because tests need a valid model.

    ``affected_since`` limits the run to products affected since that git ref
    (FR-072). The repository is linted and loaded once.
    """
    linted = lint(root)
    config = linted.config
    if level is Level.LIVE:
        raise NotImplementedError("live tests are not implemented yet")
    errors = [f for f in linted.findings if f.severity is Severity.ERROR]
    if errors:
        return TestResult(config, sort_findings(errors), 0)
    if affected_since is not None:
        from dpspec.diff.affected import affected_products

        affected = affected_products(root, affected_since, linted.model)
        products = affected if products is None else products & affected
    if level is Level.TRANSLATION:
        from dpspec.translate.run import translate

        translated = translate(root, check=True, products=products, linted=linted)
        return TestResult(
            translated.config,
            translated.findings,
            len(translated.outputs),
            translated.suppressed,
            products,
        )
    findings, ran = run_fixtures(linted.model, runner, products)
    unknown = {f.rule_id for f in findings} - {r.id for r in registry.all_rules()}
    if unknown:
        raise RuntimeError(f"unregistered rule ids: {sorted(unknown)}")
    active, suppressed = apply_config(findings, config)
    return TestResult(config, sort_findings(active), ran, suppressed, products)


__all__ = ["Level", "TestResult", "run_tests"]
