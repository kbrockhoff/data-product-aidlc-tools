"""LAY rules: the business and technical layers agree (spec FR-003, FR-011 to FR-015).

Promises in the business document (ODPI ODPS) are checked against the
contracts (ODCS) they cover. An SLA or data quality profile named ``default``
covers every contract exposed through an access profile. Another profile
covers the contracts of the access profiles it is bound to, wherever the
business document puts an ``SLA`` or ``dataQuality`` reference next to an
``access`` reference (for example in a pricing plan offering).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any, cast

from ruamel.yaml import YAML

from dpspec.findings import Finding, Severity
from dpspec.model.resolve import Contract, Model, Product
from dpspec.model.yamldoc import YamlDocument, pointer

Json = Any


@dataclass(frozen=True)
class SlaMapping:
    property: str
    higher_is_stronger: bool


@dataclass(frozen=True)
class Mappings:
    status: dict[str, str]
    sla: dict[str, SlaMapping]
    support_only: frozenset[str]
    quality: dict[str, str]
    units: dict[str, float]
    contract_sla: dict[str, bool]  # ODCS SLA property -> higher is stronger


@cache
def mappings() -> Mappings:
    loader: Any = YAML(typ="safe", pure=True)
    data = cast(
        dict[str, Any], loader.load(files("dpspec").joinpath("mappings.yaml").read_text("utf-8"))
    )
    sla = {
        dim: SlaMapping(str(entry["property"]), entry["stronger"] == "higher")
        for dim, entry in cast(dict[str, dict[str, str]], data["sla"]).items()
    }
    return Mappings(
        status=cast(dict[str, str], data["status"]),
        sla=sla,
        support_only=frozenset(cast(list[str], data["supportOnly"])),
        quality=cast(dict[str, str], data["quality"]),
        units={k: float(v) for k, v in cast(dict[str, Any], data["units"]).items()},
        contract_sla={
            k: v == "higher" for k, v in cast(dict[str, str], data["contractSla"]).items()
        },
    )


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _finding(rule: str, message: str, doc: YamlDocument, at: str, fix: str) -> Finding:
    return Finding(rule, Severity.ERROR, message, doc.location(at), fix)


def business_details(odpi: YamlDocument) -> tuple[str, dict[str, Json]]:
    """The language and product details lint reads: ``en`` if present, else the first."""
    details = _dict(_dict(_dict(odpi.data).get("product")).get("details"))
    lang = "en" if "en" in details else (sorted(details)[0] if details else "en")
    return lang, _dict(details.get(lang))


_details = business_details


def _deref(odpi: YamlDocument, value: Json) -> tuple[str | None, Json]:
    """Follow an in-document {$ref: '#/...'} once. Return (pointer, target)."""
    ref = _dict(value).get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        return ref[1:], odpi.get(ref[1:])
    return None, value


# --- identity, name, version, status ----------------------------------------


def _identity(product: Product, odpi: YamlDocument, bitol: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    lang, details = _details(odpi)
    base = pointer("product", "details", lang)
    technical = _dict(bitol.data)
    checks = (
        ("LAY004", "productID", "id", "product id"),
        ("LAY001", "name", "name", "name"),
        ("LAY002", "productVersion", "version", "version"),
    )
    for rule, business_key, technical_key, what in checks:
        business, tech = details.get(business_key), technical.get(technical_key)
        if business is not None and tech is not None and str(business) != str(tech):
            findings.append(
                _finding(
                    rule,
                    f"business {what} {business!r} does not match technical {what} {tech!r}",
                    odpi,
                    f"{base}/{business_key}",
                    f"Make {business_key} in product.odpi.yaml equal {technical_key} in"
                    " product.bitol.yaml.",
                )
            )
    status = details.get("status")
    expected = mappings().status.get(str(status)) if status is not None else None
    if expected is not None:
        if technical.get("status") is not None and technical.get("status") != expected:
            findings.append(
                _finding(
                    "LAY003",
                    f"business status {status!r} maps to {expected!r}, but the technical"
                    f" status is {technical.get('status')!r} (mappings.yaml status)",
                    bitol,
                    "/status",
                    f"Set status to {expected!r}, or change the business status.",
                )
            )
        for contract in product.contracts:
            actual = _dict(contract.document.data).get("status")
            if actual is not None and actual != expected:
                findings.append(
                    _finding(
                        "LAY003",
                        f"business status {status!r} maps to {expected!r}, but contract"
                        f" {contract.name or contract.id} has status {actual!r}"
                        " (mappings.yaml status)",
                        contract.document,
                        "/status",
                        f"Set status to {expected!r}, or change the business status.",
                    )
                )
    return findings


# --- contracts, access profiles, and what the business document holds --------


def _profile_contract_ids(odpi: YamlDocument) -> dict[str, str]:
    """Contract profile pointer -> contract id, for ODCS profiles."""
    result: dict[str, str] = {}
    profiles = _dict(_dict(_dict(odpi.data).get("product")).get("contract"))
    for name, raw in profiles.items():
        profile = _dict(raw)
        if profile.get("type") == "ODCS" and isinstance(profile.get("id"), str):
            result[pointer("product", "contract", name)] = cast(str, profile["id"])
    return result


def _access_contracts(odpi: YamlDocument) -> dict[str, str | None]:
    """Access profile pointer -> contract id it exposes (None when unknown)."""
    by_profile = _profile_contract_ids(odpi)
    result: dict[str, str | None] = {}
    access = _dict(_dict(_dict(odpi.data).get("product")).get("dataAccess"))
    for name, raw in access.items():
        at = pointer("product", "dataAccess", name)
        target_at, target = _deref(odpi, _dict(raw).get("contract"))
        contract_id = by_profile.get(target_at or "") if target_at else _dict(target).get("id")
        result[at] = contract_id if isinstance(contract_id, str) else None
    return result


def _contract_versions(product: Product, odpi: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    owned = {c.id: c for c in product.contracts}
    profiles = _dict(_dict(_dict(odpi.data).get("product")).get("contract"))
    for name, raw in profiles.items():
        profile = _dict(raw)
        contract = owned.get(str(profile.get("id")))
        if profile.get("type") != "ODCS" or contract is None:
            continue
        api = str(_dict(contract.document.data).get("apiVersion", "")).removeprefix("v")
        declared = profile.get("contractVersion")
        if declared is not None and api and str(declared) != api:
            findings.append(
                _finding(
                    "LAY010",
                    f"contract profile {name!r} declares contractVersion {declared!r}, but the"
                    f" contract uses ODCS {api}",
                    odpi,
                    pointer("product", "contract", name, "contractVersion"),
                    f"Set contractVersion to {api!r}; it is the version of the contract"
                    " standard, not of the contract.",
                )
            )
    return findings


def _exposed_ports(product: Product, odpi: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    output_ids = {p.contract_id for p in product.ports if p.kind == "output" and p.contract_id}
    owned = {c.id for c in product.contracts}
    for at, contract_id in _access_contracts(odpi).items():
        # A contract the product does not own is already reported as REF010.
        if contract_id in owned and contract_id not in output_ids:
            findings.append(
                _finding(
                    "LAY007",
                    f"access profile offers contract {contract_id}, which no output port in"
                    " product.bitol.yaml declares",
                    odpi,
                    at + "/contract",
                    "Add an output port with this contractId, or remove the access profile.",
                )
            )
    return findings


PLATFORM_FIELDS = ("accessURL", "authenticationMethod")


def _platform_content(odpi: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    access = _dict(_dict(_dict(odpi.data).get("product")).get("dataAccess"))
    for name, raw in access.items():
        for key in PLATFORM_FIELDS:
            if key in _dict(raw):
                findings.append(
                    _finding(
                        "LAY008",
                        f"{key} is written by hand; endpoints and authentication come from"
                        " the platform binding when the product is published",
                        odpi,
                        pointer("product", "dataAccess", name, key),
                        f"Remove {key}; put the platform value in a binding.",
                    )
                )
    product = _dict(_dict(odpi.data).get("product"))
    if "schema" in product:
        findings.append(
            _finding(
                "LAY008",
                "the business document inlines a schema; schemas belong only in contracts",
                odpi,
                "/product/schema",
                "Remove the schema and reference the contract instead.",
            )
        )
    return findings


# --- SLA and data quality promises --------------------------------------------


def _bindings(odpi: YamlDocument, section: str) -> dict[str, set[str]]:
    """Profile pointer -> access profile pointers it is bound to."""
    bound: dict[str, set[str]] = {}

    def walk(node: Json) -> None:
        if isinstance(node, dict):
            mapping = cast(dict[str, Json], node)
            profile_at, _ = _deref(odpi, mapping.get(section))
            access_at, _ = _deref(odpi, mapping.get("access"))
            if profile_at and access_at:
                bound.setdefault(profile_at, set()).add(access_at)
            for value in mapping.values():
                walk(value)
        elif isinstance(node, list):
            for value in cast(list[Json], node):
                walk(value)

    walk(odpi.data)
    return bound


def _covered(
    product: Product, odpi: YamlDocument, section: str
) -> list[tuple[str, str, list[Contract]]]:
    """(profile name, profile pointer, contracts it covers) for declarative profiles."""
    owned = {c.id: c for c in product.contracts}
    access = _access_contracts(odpi)
    exposed = sorted({cid for cid in access.values() if cid in owned})
    bindings = _bindings(odpi, section)
    profiles = _dict(_dict(_dict(_dict(odpi.data).get("product")).get(section)).get("declarative"))
    result: list[tuple[str, str, list[Contract]]] = []
    for name in profiles:
        at = pointer("product", section, "declarative", name)
        if name == "default":
            ids = exposed
        else:
            ids = sorted({cid for a in bindings.get(at, set()) if (cid := access.get(a)) in owned})
        result.append((name, at, [owned[i] for i in ids if i in owned]))
    return result


def _number(value: Json) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _scale(unit: Json) -> float | None:
    if not isinstance(unit, str):
        return None
    if unit.lower() == "percent":
        return 1.0
    return mappings().units.get(unit.lower())


def _sla_values(contract: Contract, prop: str) -> list[tuple[float, str | None]]:
    """(value in base units, output port it is scoped to) for one SLA property."""
    result: list[tuple[float, str | None]] = []
    for raw in _list(_dict(contract.document.data).get("slaProperties")):
        entry = _dict(raw)
        if entry.get("property") != prop:
            continue
        value, scale = _number(entry.get("value")), _scale(entry.get("unit"))
        if value is None or scale is None:
            continue
        port = next(
            (
                str(_dict(c).get("value"))
                for c in _list(entry.get("customProperties"))
                if _dict(c).get("property") == "outputPort"
            ),
            None,
        )
        result.append((value * scale, port))
    return result


def _sla(product: Product, odpi: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    table = mappings()
    for name, at, contracts in _covered(product, odpi, "SLA"):
        dims = _list(_dict(odpi.get(at)).get("dimensions"))
        for index, raw in enumerate(dims):
            dim = _dict(raw)
            dimension = str(dim.get("dimension"))
            dim_at = f"{at}/dimensions/{index}"
            if dimension in table.support_only:
                continue
            mapping = table.sla.get(dimension)
            if mapping is None:
                findings.append(
                    Finding(
                        "LAY009",
                        Severity.INFO,
                        f"SLA dimension {dimension!r} has no contract mapping; review it by hand",
                        odpi.location(dim_at),
                        None,
                    )
                )
                continue
            objective, scale = _number(dim.get("objective")), _scale(dim.get("unit"))
            if objective is None or scale is None:
                continue
            offered = objective * scale

            def meets(
                value: float, mapping: SlaMapping = mapping, offered: float = offered
            ) -> bool:
                return value >= offered if mapping.higher_is_stronger else value <= offered

            relevant = [(c, _sla_values(c, mapping.property)) for c in contracts]
            relevant = [(c, v) for c, v in relevant if v]
            if contracts and not relevant:
                findings.append(
                    _finding(
                        "LAY005",
                        f"SLA profile {name!r} offers {dimension}, but no contract it covers"
                        f" has a {mapping.property} SLA property (mappings.yaml sla)",
                        odpi,
                        dim_at,
                        f"Add {mapping.property} to a contract's slaProperties, or stop"
                        " offering it.",
                    )
                )
                continue
            for contract, values in relevant:
                unscoped = [v for v, port in values if port is None]
                scoped = [v for v, port in values if port is not None]
                # The default profile covers every port, so every value must meet the
                # offer. A bound profile covers ports the business document does not
                # name, so one port-scoped value meeting it is enough.
                ok = all(meets(v) for v in unscoped) and (
                    not scoped
                    or (
                        all(meets(v) for v in scoped)
                        if name == "default"
                        else any(map(meets, scoped))
                    )
                )
                if not ok:
                    findings.append(
                        _finding(
                            "LAY005",
                            f"SLA profile {name!r} offers {dimension} {dim.get('objective')}"
                            f" {dim.get('unit')}, stronger than contract"
                            f" {contract.name or contract.id} ({mapping.property}) guarantees"
                            " (mappings.yaml sla)",
                            odpi,
                            dim_at + "/objective",
                            "Offer no more than the contract guarantees, or strengthen the"
                            " contract.",
                        )
                    )
    return findings


def _quality_dimensions(node: Json) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        mapping = cast(dict[str, Json], node)
        for rule in _list(mapping.get("quality")):
            dimension = _dict(rule).get("dimension")
            if isinstance(dimension, str):
                found.add(dimension)
        for value in mapping.values():
            found |= _quality_dimensions(value)
    elif isinstance(node, list):
        for value in cast(list[Json], node):
            found |= _quality_dimensions(value)
    return found


def _quality(product: Product, odpi: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []
    table = mappings().quality
    for name, at, contracts in _covered(product, odpi, "dataQuality"):
        tested: set[str] = set()
        for contract in contracts:
            tested |= _quality_dimensions(contract.document.data)
        for index, raw in enumerate(_list(_dict(odpi.get(at)).get("dimensions"))):
            dimension = str(_dict(raw).get("dimension"))
            wanted = table.get(dimension, dimension)
            if contracts and wanted not in tested:
                findings.append(
                    _finding(
                        "LAY006",
                        f"data quality profile {name!r} offers {dimension}, but no ODCS quality"
                        f" rule with dimension {wanted!r} backs it (mappings.yaml quality)",
                        odpi,
                        f"{at}/dimensions/{index}",
                        f"Add a quality rule with dimension: {wanted} to the contract.",
                    )
                )
    return findings


def check(model: Model) -> list[Finding]:
    findings: list[Finding] = []
    for product in model.products:
        odpi, bitol = product.files.odpi, product.files.bitol
        if odpi is None or bitol is None:
            continue
        findings += _identity(product, odpi, bitol)
        findings += _contract_versions(product, odpi)
        findings += _exposed_ports(product, odpi)
        findings += _platform_content(odpi)
        findings += _sla(product, odpi)
        findings += _quality(product, odpi)
    return findings
