"""Registry of lint rules with stable IDs (spec FR-033, plan "Rules").

Every finding's rule ID is registered here with its family, default
severity, and documentation. Rule reference pages are generated from this
registry. IDs are never reused: a retired rule keeps its entry with
``retired=True``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from dpspec.findings import Severity


class Family(StrEnum):
    SCH = "Official schema"
    STR = "Strict profile"
    REF = "References and cycles"
    LAY = "Layer consistency"
    POL = "Organization policy"
    NEU = "Neutrality"
    ACC = "Access policy"
    CFG = "Configuration"


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    title: str
    description: str
    retired: bool = False

    @property
    def family(self) -> Family:
        return Family[self.id[:3]]


_RULES: dict[str, Rule] = {}


def register(*rules: Rule) -> None:
    for rule in rules:
        if rule.id in _RULES:
            raise ValueError(f"rule {rule.id} is registered twice")
        Family[rule.id[:3]]  # the prefix must name a family
        _RULES[rule.id] = rule


def get(rule_id: str) -> Rule:
    return _RULES[rule_id]


def all_rules() -> list[Rule]:
    return [_RULES[k] for k in sorted(_RULES)]


E = Severity.ERROR

register(
    Rule("SCH001", E, "File is not valid YAML",
         "The file cannot be read or parsed, or has duplicate keys."),
    Rule("SCH002", E, "Document fails its official schema",
         "The document is not valid against the pinned official JSON Schema of its standard."),
    Rule("STR001", E, "Document fails the strict profile",
         "The document passes the official schema but uses a field the standard does not"
         " define, or a prose-defined field in the wrong form."),
    Rule("REF001", E, "Product is missing a document",
         "A product directory needs both product.odpi.yaml and product.bitol.yaml."),
    Rule("REF002", E, "Duplicate product id", "Two products declare the same Bitol ODPS id."),
    Rule("REF003", E, "Duplicate contract id", "Two contracts declare the same ODCS id."),
    Rule("REF004", E, "Port contract not found",
         "An output or management port names a contract that is not in the product's"
         " contracts/ directory."),
    Rule("REF005", E, "Port exposes another product's contract",
         "A product may only expose contracts it owns."),
    Rule("REF006", E, "Input contract not found",
         "An input port names a contract that is not in the repository and has no"
         " dpspecContractSource reference."),
    Rule("REF007", E, "Invalid contract source",
         "A dpspecContractSource value is not a valid pinned git reference."),
    Rule("REF008", E, "Contract source not fetched",
         "A pinned git reference has not been fetched into the cache. Run `dpspec lint --fetch`."),
    Rule("REF009", E, "Contract source mismatch",
         "The referenced file cannot be loaded or has a different contract id."),
    Rule("REF010", E, "Business contract profile not found",
         "An ODPI contract profile of type ODCS names a contract the product does not own."),
    Rule("REF011", E, "Dangling $ref",
         "A $ref in the business document does not resolve within the document."),
    Rule("REF012", E, "Dependency cycle",
         "Products depend on each other in a cycle through their input ports."),
    Rule("POL001", E, "Product has no owner",
         "The Bitol ODPS team must have at least one member with role owner."),
    Rule("POL002", E, "Output port has no contract",
         "Each output port must name a contract with contractId."),
    Rule("POL003", E, "Column has no classification",
         "Each property in a contract schema must have a classification."),
    Rule("NEU001", E, "Cloud resource ARN in specification",
         "Account-specific ARNs belong in a binding."),
    Rule("NEU002", E, "Cloud account id in specification",
         "Account ids belong in a binding."),
    Rule("NEU003", E, "Cloud region in specification", "Regions belong in a binding."),
    Rule("NEU004", E, "Platform hostname in specification",
         "Engine and cloud service hostnames belong in a binding."),
    Rule("NEU005", E, "Contract declares servers",
         "ODCS servers are supplied from the binding by translators, not written in the"
         " contract."),
    Rule("CFG001", E, "Suppression without a reason",
         "Every suppression in dpspec.yaml needs a rule, a path, and a reason. Suppressions"
         " without a reason are ignored."),
    Rule("CFG002", E, "Invalid configuration", "dpspec.yaml does not match its schema."),
)  # fmt: skip
