"""Findings reported by every command (spec FR-033)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"error": 3, "warning": 2, "info": 1}[self.value]


@dataclass(frozen=True)
class Location:
    """Where a finding applies: a repository-relative file and a JSON Pointer."""

    file: str
    pointer: str = ""
    line: int | None = None
    column: int | None = None


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    message: str
    location: Location | None = None
    fix: str | None = None

    def sort_key(self) -> tuple[str, int, int, str, str, str]:
        loc = self.location
        return (
            loc.file if loc else "",
            (loc.line or 0) if loc else 0,
            (loc.column or 0) if loc else 0,
            self.rule_id,
            loc.pointer if loc else "",
            self.message,
        )


def sort_findings(findings: list[Finding]) -> list[Finding]:
    """Return findings in the stable order every reporter uses (spec FR-034)."""
    return sorted(findings, key=Finding.sort_key)
