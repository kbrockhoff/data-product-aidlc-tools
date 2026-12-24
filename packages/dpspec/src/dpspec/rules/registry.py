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
    CMP = "Compatibility"
    TRN = "Translation"
    TST = "Specification tests"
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


E, W, INFO = Severity.ERROR, Severity.WARNING, Severity.INFO

register(
    Rule("SCH001", E, "File is not valid YAML",
         "The file cannot be read or parsed, or has duplicate keys."),
    Rule("SCH002", E, "Document fails its official schema",
         "The document is not valid against the pinned official JSON Schema of its standard."),
    Rule("SCH003", E, "Component fails its schema",
         "A components/*.component.yaml file does not match data-component/v1.json."),
    Rule("SCH004", E, "Binding fails its schema",
         "A bindings/*.yaml file does not match binding/v1.json."),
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
    Rule("REF013", E, "Linked component not found",
         "A dpspecComponent authoritative definition points to a file that is not a component"
         " of this product."),
    Rule("REF014", W, "Component not linked",
         "A component file is not linked from product.bitol.yaml or one of the product's"
         " contracts."),
    Rule("REF015", E, "Transformation code not found",
         "A transformation's code.path does not exist inside the repository."),
    Rule("REF016", E, "Component target not found",
         "A component names a port, contract, schema object, or component that does not exist."),
    Rule("REF017", E, "Duplicate component id", "Two components in a product share an id."),
    Rule("LAY001", E, "Name differs between layers",
         "The business name must equal the Bitol ODPS name."),
    Rule("LAY002", E, "Version differs between layers",
         "ODPI productVersion must equal the Bitol ODPS version, which is authoritative."),
    Rule("LAY003", E, "Status does not follow the status mapping",
         "The Bitol ODPS status and each owned contract's status must equal the mapped ODPI"
         " status (mappings.yaml status, spec FR-011)."),
    Rule("LAY004", E, "Product id differs between layers",
         "ODPI productID must equal the Bitol ODPS id."),
    Rule("LAY005", E, "Offered SLA is stronger than the contract",
         "Each offered SLA dimension must be guaranteed by an equal or stronger SLA property"
         " in every contract it covers (spec FR-012, FR-014)."),
    Rule("LAY006", E, "Offered data quality is not tested",
         "Each offered data quality dimension must be backed by an ODCS quality rule with the"
         " mapped dimension (spec FR-013)."),
    Rule("LAY007", E, "Business document offers an undeclared output port",
         "An access profile may expose only contracts declared on Bitol output ports"
         " (spec FR-003)."),
    Rule("LAY008", E, "Business document holds technical or platform content",
         "Schemas belong in contracts; endpoints and authentication come from the binding"
         " (spec FR-015)."),
    Rule("LAY009", INFO, "SLA dimension needs manual review",
         "The offered SLA dimension has no automatic mapping to a contract SLA property."),
    Rule("LAY010", E, "Contract standard version differs",
         "An ODPI contract profile's contractVersion is the version of the contract standard"
         " and must equal the contract's apiVersion."),
    Rule("LAY011", E, "Business document links a component",
         "Only the technical layer links delivery components (spec FR-005)."),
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
    Rule("NEU006", E, "Secret value in binding",
         "Bindings hold references to secrets, never their values (spec FR-009)."),
    Rule("ACC001", E, "Access policy file not found",
         "An access policy component references an authztools.yaml that does not exist in the"
         " product repository (spec FR-024)."),
    Rule("ACC002", E, "Not a valid authztools configuration",
         "authztools config refused the referenced authztools.yaml (spec FR-024, research R4)."),
    Rule("ACC010", E, "Contract role not covered by the access policy",
         "An ODCS role of a contract with tables is not granted its access level on any of"
         " them in the authztools report's effective access (spec FR-024)."),
    Rule("ACC011", W, "Principal has access but is not a contract role",
         "A principal of the Lake Formation target can access a contract table through the"
         " policy, but the contract does not declare it as a role (spec FR-024)."),
    Rule("ACC012", W, "Role access level not mapped",
         "The ODCS access value of a role is not an action in the Lake Formation target's"
         " permissions, so the role cannot be matched (spec FR-024)."),
    Rule("ACC020", E, "Access policy snapshot cannot be checked",
         "An access policy's authztools project has a Lake Formation target, but its"
         " configuration, target config, or entity snapshot cannot be read (research R4)."),
    Rule("ACC021", E, "Contract table or column missing from the policy snapshot",
         "authztools tags and grants only what its entity snapshot lists, so every table and"
         " column of the contract needs an entity (research R4, D4)."),
    Rule("ACC022", E, "Policy snapshot classification differs from the contract",
         "The snapshot's rank for a table or column differs from the contract's"
         " classification (the most restrictive for a table), or the classification has no"
         " value in the target's LF-Tag. The contract is the source (research R4, D4)."),
    Rule("ACC100", W, "Access policies not validated",
         "No authztools report was available for a referenced policy: authztools or its"
         " toolchain is missing, no --authz-bundle matches, or lint ran with --no-authz"
         " (spec FR-025)."),
    Rule("ACC101", E, "authztools refused the access policy",
         "authztools report refused the configuration and wrote no report (spec FR-025)."),
    Rule("ACC110", E, "authztools finding",
         "A finding of the authztools report, at its own severity (error, warning, or note as"
         " info); the message starts with the authztools rule id (spec FR-025)."),
    Rule("ACC120", E, "authztools verdict failed",
         "The authztools report verdict fails for a reason other than an error finding: a"
         " violated, unknown, or unrun property, insufficient assurance, or an unacknowledged"
         " untranslatable rule (spec FR-025)."),
    Rule("CMP001", E, "Breaking change without a major version increment",
         "diff found a breaking contract change (spec FR-040) and the contract's major version"
         " was not incremented in the same change (FR-041)."),
    Rule("CMP002", INFO, "Breaking change accepted",
         "A breaking contract change comes with a major version increment (FR-041)."),
    Rule("CMP003", INFO, "Compatible contract change", "A contract change that FR-040 does not"
         " classify as breaking."),
    Rule("CMP004", W, "SLA change in an unknown direction",
         "An SLA on a published output port changed, but its property or unit has no direction"
         " in mappings.yaml contractSla, so diff cannot tell whether it weakens."),
    Rule("CMP005", W, "Contract removed",
         "A contract was deleted. Consumers lose their input; deprecate or retire it first."),
    Rule("CMP006", E, "Contract id changed",
         "A contract file keeps its path but declares a new id. Consumers name contracts by"
         " id, so they lose their input; no version increment makes this compatible."),
    Rule("CMP010", INFO, "Business change",
         "Pricing, license, or the offered SLA changed in the business document (FR-042)."),
    Rule("CMP020", INFO, "Affected consumer",
         "A product in the same repository consumes a changed contract (FR-043)."),
    Rule("CMP021", INFO, "Consumers in other repositories not checked",
         "Finding consumers across repositories waits for a registry or catalog (FR-043)."),
    Rule("TRN001", E, "Target cannot enforce an access, classification, or retention feature",
         "The translator marked a fail-closed feature unsupported. translate fails, writes no"
         " files, and the finding cannot be downgraded or suppressed (spec FR-065)."),
    Rule("TRN002", W, "Feature not translated",
         "The translator marked a feature unsupported. It is not in the output (FR-064)."),
    Rule("TRN003", INFO, "Feature approximated",
         "The target expresses the feature only approximately (FR-064)."),
    Rule("TRN004", E, "Generated file out of date",
         "translate --check found a committed generated file that differs from what the"
         " specification generates, is missing, or is no longer generated (FR-067)."),
    Rule("TRN005", E, "Binding settings invalid for translator",
         "The binding's settings do not match the translator's settings schema."),
    Rule("TRN006", E, "No translator for target",
         "No installed translator on the allow list has the binding's target name (FR-061)."),
    Rule("TRN007", E, "Translator wrote an invalid path",
         "Output paths must be relative, inside the output directory, and not the coverage"
         " file."),
    Rule("TRN008", E, "Translator failed", "The translator raised an error."),
    Rule("TRN009", E, "Product not translated because of lint errors",
         "Translators take a validated model (FR-060); fix the lint errors first."),
    Rule("TRN010", E, "Generated directory without a binding",
         "translate --check found a generated/<target>/<environment> directory that no binding"
         " produces, for example after a binding was renamed or deleted. translate removes it."),
    Rule("TST001", E, "Quality rule failed",
         "A contract quality rule failed on the test data (spec FR-051, FR-053)."),
    Rule("TST002", E, "Schema check failed",
         "The test data breaks the contract schema: a required, enum, unique, primary key,"
         " or relationship check failed."),
    Rule("TST003", W, "Check could not be evaluated",
         "The test engine could not evaluate a check or a contract, for example because a"
         " fixture file is unreadable."),
    Rule("TST004", INFO, "Quality rule not run",
         "The rule cannot be run by a machine, such as a text rule, or the engine produced no"
         " check for it."),
    Rule("TST005", W, "Quality rule without an id",
         "A quality rule needs an id so its result can be reported; it was not run."),
    Rule("TST006", W, "Quality rule not run because of an engine limitation",
         "Several rules of the same metric on one object or property share a check key in"
         " datacontract-cli (issue 1876); they were not run."),
    Rule("TST007", W, "Quality rule failed at warning severity",
         "A quality rule with severity warning failed on the test data."),
    Rule("TST010", INFO, "Quality rule passed", "A contract quality rule passed."),
    Rule("CFG001", E, "Suppression without a reason",
         "Every suppression in dpspec.yaml needs a rule, a path, and a reason. Suppressions"
         " without a reason are ignored."),
    Rule("CFG002", E, "Invalid configuration", "dpspec.yaml does not match its schema."),
)  # fmt: skip
