"""Reporters for findings: text for people, JSON for tools, GitHub annotations."""

from __future__ import annotations

import json
from collections import Counter
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any

from dpspec import __version__
from dpspec.config import Suppression
from dpspec.findings import Finding, Severity


class Format(StrEnum):
    TEXT = "text"
    JSON = "json"
    GITHUB = "github"


def _finding(finding: Finding) -> dict[str, Any]:
    loc = finding.location
    return {
        "ruleId": finding.rule_id,
        "severity": finding.severity.value,
        "message": finding.message,
        "file": loc.file if loc else None,
        "pointer": loc.pointer if loc else None,
        "line": loc.line if loc else None,
        "column": loc.column if loc else None,
        "fix": finding.fix,
    }


def to_json(
    command: str,
    findings: list[Finding],
    suppressed: list[tuple[Finding, Suppression]],
    fail_on: Severity,
    failed: bool,
) -> str:
    counts = Counter(f.severity for f in findings)
    document = {
        "schemaVersion": 1,
        "tool": {"name": "dpspec", "version": __version__},
        "command": command,
        "summary": {
            "error": counts[Severity.ERROR],
            "warning": counts[Severity.WARNING],
            "info": counts[Severity.INFO],
            "suppressed": len(suppressed),
            "failOn": fail_on.value,
            "failed": failed,
        },
        "findings": [_finding(f) for f in findings],
        "suppressed": [
            {
                **_finding(f),
                "suppression": {
                    "reason": s.reason,
                    "file": s.location.file,
                    "line": s.location.line,
                },
            }
            for f, s in suppressed
        ],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _summary(findings: list[Finding], suppressed: int) -> str:
    counts = Counter(f.severity for f in findings)
    summary = (
        f"{_plural(counts[Severity.ERROR], 'error')}, "
        f"{_plural(counts[Severity.WARNING], 'warning')}, {counts[Severity.INFO]} info"
    )
    if suppressed:
        summary += f" ({suppressed} suppressed)"
    return summary if findings else f"No findings. {summary}"


def _lines(findings: list[Finding]) -> list[str]:
    lines: list[str] = []
    current: str | None = None
    for finding in findings:
        loc = finding.location
        file = loc.file if loc else "(repository)"
        if file != current:
            if current is not None:
                lines.append("")
            lines.append(file)
            current = file
        position = f"{loc.line}:{loc.column or 1}" if loc and loc.line else "-"
        lines.append(
            f"  {position:>8}  {finding.severity.value:<7}  {finding.rule_id}  {finding.message}"
        )
        if finding.fix:
            lines.append(f"  {'':>8}  {'':<7}  {'':6}  fix: {finding.fix}")
    return lines


def to_text(findings: list[Finding], suppressed: int) -> str:
    lines = _lines(findings)
    if lines:
        lines.append("")
    lines.append(_summary(findings, suppressed))
    return "\n".join(lines) + "\n"


def to_sections(
    sections: list[tuple[str, list[Finding]]], suppressed: int, header: str = ""
) -> str:
    """Text output in titled sections; an empty section says so (spec FR-042)."""
    lines: list[str] = [header, ""] if header else []
    for title, findings in sections:
        lines.append(f"== {title} ==")
        lines += _lines(findings) or ["  none"]
        lines.append("")
    lines.append(_summary([f for _, group in sections for f in group], suppressed))
    return "\n".join(lines) + "\n"


def _escape_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(value: str) -> str:
    return _escape_data(value).replace(":", "%3A").replace(",", "%2C")


GITHUB_LEVEL = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "notice"}


def to_github(findings: list[Finding], prefix: str) -> str:
    """GitHub Actions workflow commands, one annotation per finding.

    ``prefix`` is the linted root relative to the repository root, so file
    paths match the files in the pull request.
    """
    out: list[str] = []
    for finding in findings:
        props: list[str] = []
        loc = finding.location
        if loc:
            file = str(PurePosixPath(prefix) / loc.file) if prefix not in ("", ".") else loc.file
            props.append(f"file={_escape_property(file)}")
            if loc.line:
                props.append(f"line={loc.line}")
            if loc.column:
                props.append(f"col={loc.column}")
        props.append(f"title={_escape_property(finding.rule_id)}")
        message = finding.message + (f"\nFix: {finding.fix}" if finding.fix else "")
        out.append(f"::{GITHUB_LEVEL[finding.severity]} {','.join(props)}::{_escape_data(message)}")
    return "\n".join(out) + ("\n" if out else "")
