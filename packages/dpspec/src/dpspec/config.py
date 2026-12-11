"""Repository configuration in dpspec.yaml (spec FR-019, FR-023)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

from jsonschema import Draft202012Validator

from dpspec.findings import Finding, Location, Severity
from dpspec.model.yamldoc import YamlDocument, YamlLoadError, load_yaml, pointer
from dpspec.rules import registry

CONFIG_FILE = "dpspec.yaml"
Json = Any


@dataclass(frozen=True)
class Suppression:
    rule: str
    path: str
    pointer: str
    reason: str
    location: Location

    def matches(self, finding: Finding) -> bool:
        loc = finding.location
        if finding.rule_id != self.rule or loc is None:
            return False
        if not fnmatchcase(loc.file, self.path):
            return False
        return (
            not self.pointer
            or loc.pointer == self.pointer
            or loc.pointer.startswith(self.pointer + "/")
        )


@dataclass
class Config:
    fail_on: Severity = Severity.ERROR
    severities: dict[str, Severity | None] = field(default_factory=dict[str, Severity | None])
    suppressions: list[Suppression] = field(default_factory=list[Suppression])
    # Translator names translate may load; None means the first-party defaults (FR-061).
    translators: list[str] | None = None


@cache
def _validator() -> Draft202012Validator:
    schema = json.loads(files("dpspec.schemas").joinpath("config/v1.json").read_text("utf-8"))
    return Draft202012Validator(schema)


def _bad(doc: YamlDocument, at: str, message: str) -> Finding:
    return Finding("CFG002", Severity.ERROR, message, doc.location(at), None)


def load_config(root: Path) -> tuple[Config, list[Finding]]:
    """Load dpspec.yaml from ``root``. Missing file gives the defaults."""
    path = root / CONFIG_FILE
    if not path.is_file():
        return Config(), []
    try:
        doc = load_yaml(path, CONFIG_FILE)
    except YamlLoadError as error:
        location = Location(CONFIG_FILE, "", error.line, error.column)
        return Config(), [Finding("CFG002", Severity.ERROR, str(error), location)]
    validator: Any = _validator()
    errors: list[Any] = sorted(
        validator.iter_errors(doc.data), key=lambda e: [str(p) for p in e.absolute_path]
    )
    if errors:
        return Config(), [
            _bad(doc, pointer(*[p for p in e.absolute_path if isinstance(p, str | int)]), e.message)
            for e in errors
        ]
    data = cast(dict[str, Json], doc.data)
    findings: list[Finding] = []
    known = {r.id for r in registry.all_rules()}
    config = Config(fail_on=Severity(data.get("failOn", "error")))
    if "translators" in data:
        allow = cast(dict[str, list[str]], data["translators"]).get("allow", [])
        config.translators = sorted(allow)
    for rule_id, level in cast(dict[str, str], data.get("rules", {})).items():
        if rule_id not in known:
            findings.append(_bad(doc, pointer("rules", rule_id), f"unknown rule {rule_id}"))
            continue
        config.severities[rule_id] = None if level == "off" else Severity(level)
    for index, raw in enumerate(cast(list[dict[str, str]], data.get("suppressions", []))):
        at = pointer("suppressions", index)
        if raw["rule"] not in known:
            findings.append(_bad(doc, at + "/rule", f"unknown rule {raw['rule']}"))
            continue
        reason = raw.get("reason", "").strip()
        if not reason:
            findings.append(
                Finding(
                    "CFG001",
                    Severity.ERROR,
                    f"suppression of {raw['rule']} for {raw['path']} has no reason and is ignored",
                    doc.location(at),
                    "Add a reason explaining why the finding is accepted.",
                )
            )
            continue
        config.suppressions.append(
            Suppression(raw["rule"], raw["path"], raw.get("pointer", ""), reason, doc.location(at))
        )
    return config, findings
