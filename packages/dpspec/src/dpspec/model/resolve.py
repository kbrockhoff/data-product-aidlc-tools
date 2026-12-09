"""Link products, ports, contracts, and business-document profiles (spec FR-017).

The resolver builds one model for the whole repository. It reports references
it cannot follow as REF findings. Checks that compare linked values, such as
names and versions across layers, are left to the LAY rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from dpspec.findings import Finding, Severity
from dpspec.model.loader import ProductFiles, load_products
from dpspec.model.refs import GitRef, GitRefError, is_git_ref, lookup, parse_git_ref
from dpspec.model.yamldoc import YamlDocument, YamlLoadError, load_yaml, pointer

Json = Any

# Bitol custom property on an input port that locates a contract in another
# product repository, as a pinned git reference.
CONTRACT_SOURCE_PROPERTY = "dpspecContractSource"
PORT_KINDS = (("input", "inputPorts"), ("output", "outputPorts"), ("management", "managementPorts"))


@dataclass
class Contract:
    id: str
    version: str | None
    name: str | None
    document: YamlDocument
    owner: str | None  # product directory, None for a contract from another repository
    source: GitRef | None = None


@dataclass
class Port:
    kind: str  # input, output, or management
    name: str
    pointer: str  # in the technical document
    contract_id: str | None
    contract: Contract | None = None
    source: GitRef | None = None


@dataclass
class Product:
    files: ProductFiles
    id: str | None
    contracts: list[Contract] = field(default_factory=list[Contract])
    ports: list[Port] = field(default_factory=list[Port])

    @property
    def directory(self) -> str:
        return self.files.directory


@dataclass(frozen=True)
class Dependency:
    consumer: str  # product directory
    producer: str | None  # product directory, None when in another repository
    port: str
    contract_id: str
    source: str | None  # git reference text for another repository


@dataclass
class Model:
    root: Path
    products: list[Product]
    contracts: dict[str, Contract]
    dependencies: list[Dependency]

    def product(self, directory: str) -> Product | None:
        return next((p for p in self.products if p.directory == directory), None)


def _as_dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _as_list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _str(value: Json) -> str | None:
    return value if isinstance(value, str) and value else None


def _error(rule: str, message: str, doc: YamlDocument, at: str, fix: str | None = None) -> Finding:
    return Finding(rule, Severity.ERROR, message, doc.location(at), fix)


def contract_source(port: dict[str, Json]) -> str | None:
    for prop in _as_list(port.get("customProperties")):
        entry = _as_dict(prop)
        if entry.get("property") == CONTRACT_SOURCE_PROPERTY:
            return _str(entry.get("value"))
    return None


def _load_external(
    ref: GitRef, contract_id: str, doc: YamlDocument, at: str, findings: list[Finding]
) -> Contract | None:
    cached = lookup(ref)
    if cached is None:
        findings.append(
            _error(
                "REF008",
                f"contract source {ref.text} has not been fetched",
                doc,
                at,
                "Run `dpspec lint --fetch` once with network access to fill the cache.",
            )
        )
        return None
    try:
        external = load_yaml(cached.file, ref.text)
    except YamlLoadError as error:
        findings.append(_error("REF009", f"cannot load {ref.text}: {error}", doc, at))
        return None
    data = _as_dict(external.data)
    if data.get("id") != contract_id:
        findings.append(
            _error(
                "REF009",
                f"{ref.text} has contract id {data.get('id')!r}, expected {contract_id!r}",
                doc,
                at,
                "Point the source at the contract with this id, or correct contractId.",
            )
        )
        return None
    return Contract(
        contract_id, _str(data.get("version")), _str(data.get("name")), external, None, ref
    )


def _index_contracts(
    products: list[Product], files: list[ProductFiles], findings: list[Finding]
) -> dict[str, Contract]:
    index: dict[str, Contract] = {}
    for product, product_files in zip(products, files, strict=True):
        for doc in product_files.contracts:
            data = _as_dict(doc.data)
            contract_id = _str(data.get("id"))
            if contract_id is None:
                continue  # the schema rules report a missing id
            contract = Contract(
                contract_id,
                _str(data.get("version")),
                _str(data.get("name")),
                doc,
                product.directory,
            )
            if contract_id in index:
                first = index[contract_id].document
                findings.append(
                    _error(
                        "REF003",
                        f"contract id {contract_id} is also used by {first.path}",
                        doc,
                        "/id",
                        "Give each contract a unique id.",
                    )
                )
            else:
                index[contract_id] = contract
            # A product always owns the contracts in its own directory, even
            # when another product reuses the id, so one duplicate does not
            # cascade into port and profile findings.
            product.contracts.append(contract)
    return index


def _link_ports(
    product: Product,
    contracts: dict[str, Contract],
    dependencies: list[Dependency],
    findings: list[Finding],
) -> None:
    doc = product.files.bitol
    if doc is None:
        return
    data = _as_dict(doc.data)
    for kind, key in PORT_KINDS:
        for index, raw in enumerate(_as_list(data.get(key))):
            entry = _as_dict(raw)
            at = pointer(key, index)
            port = Port(
                kind, _str(entry.get("name")) or f"#{index}", at, _str(entry.get("contractId"))
            )
            product.ports.append(port)
            if port.contract_id is None:
                continue
            contract_at = at + "/contractId"
            local = contracts.get(port.contract_id)
            if kind != "input":
                own = next((c for c in product.contracts if c.id == port.contract_id), None)
                if own is not None:
                    port.contract = own
                elif local is None:
                    findings.append(
                        _error(
                            "REF004",
                            f"{kind} port {port.name!r} uses contract {port.contract_id},"
                            " which is not in this product's contracts/ directory",
                            doc,
                            contract_at,
                            "Add the contract under contracts/ or correct contractId.",
                        )
                    )
                elif local.owner != product.directory:
                    findings.append(
                        _error(
                            "REF005",
                            f"{kind} port {port.name!r} uses contract {port.contract_id},"
                            f" which belongs to the product in {local.owner}",
                            doc,
                            contract_at,
                            "A product may only expose contracts it owns.",
                        )
                    )
                continue
            # Input port: a local contract, or one in another repository.
            source_text = contract_source(entry)
            if local is not None and source_text is None:
                port.contract = local
                if local.owner != product.directory:
                    dependencies.append(
                        Dependency(product.directory, local.owner, port.name, local.id, None)
                    )
                continue
            if source_text is None:
                findings.append(
                    _error(
                        "REF006",
                        f"input port {port.name!r} uses contract {port.contract_id},"
                        " which is not in this repository and has no"
                        f" {CONTRACT_SOURCE_PROPERTY} custom property",
                        doc,
                        contract_at,
                        f"Add a {CONTRACT_SOURCE_PROPERTY} custom property with a pinned"
                        " git reference to the contract.",
                    )
                )
                continue
            if not is_git_ref(source_text):
                findings.append(
                    _error(
                        "REF007",
                        f"{CONTRACT_SOURCE_PROPERTY} {source_text!r} is not a git reference",
                        doc,
                        at + "/customProperties",
                        "Use git+https://<host>/<org>/<repo>@<tag-or-commit>#<path>.",
                    )
                )
                continue
            try:
                ref = parse_git_ref(source_text)
            except GitRefError as error:
                findings.append(_error("REF007", str(error), doc, at + "/customProperties"))
                continue
            port.source = ref
            external = _load_external(ref, port.contract_id, doc, contract_at, findings)
            if external is not None:
                port.contract = external
            dependencies.append(
                Dependency(product.directory, None, port.name, port.contract_id, ref.text)
            )


def _resolve_json_ref(doc: YamlDocument, ref: str) -> bool:
    return ref == "#" or (ref.startswith("#/") and doc.get(ref[1:]) is not None)


def _walk_refs(node: Json, at: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        mapping = cast(dict[str, Json], node)
        for key, value in mapping.items():
            child = at + "/" + key.replace("~", "~0").replace("/", "~1")
            if key == "$ref" and isinstance(value, str):
                found.append((child, value))
            else:
                found.extend(_walk_refs(value, child))
    elif isinstance(node, list):
        for index, value in enumerate(cast(list[Json], node)):
            found.extend(_walk_refs(value, f"{at}/{index}"))
    return found


def _check_business(product: Product, findings: list[Finding]) -> None:
    doc = product.files.odpi
    if doc is None:
        return
    for at, ref in _walk_refs(doc.data, ""):
        if ref.startswith("#") and not _resolve_json_ref(doc, ref):
            findings.append(
                _error(
                    "REF011",
                    f"$ref {ref!r} does not resolve in this document",
                    doc,
                    at,
                    "Point $ref at an existing profile, for example '#/product/contract/default'.",
                )
            )
    owned = {c.id for c in product.contracts}
    profiles = _as_dict(_as_dict(_as_dict(doc.data).get("product")).get("contract"))
    for name, raw in profiles.items():
        profile = _as_dict(raw)
        contract_id = _str(profile.get("id"))
        if profile.get("type") != "ODCS" or contract_id is None:
            continue
        if contract_id not in owned:
            findings.append(
                _error(
                    "REF010",
                    f"contract profile {name!r} names contract {contract_id},"
                    " which is not in this product's contracts/ directory",
                    doc,
                    pointer("product", "contract", name, "id"),
                    "Use the id of one of this product's ODCS contracts.",
                )
            )


def resolve(products_files: list[ProductFiles], root: Path) -> tuple[Model, list[Finding]]:
    findings: list[Finding] = []
    products: list[Product] = []
    by_id: dict[str, Product] = {}
    for files in products_files:
        product_id = _str(_as_dict(files.bitol.data).get("id")) if files.bitol else None
        product = Product(files, product_id)
        products.append(product)
        if product_id is None or files.bitol is None:
            continue
        if product_id in by_id:
            findings.append(
                _error(
                    "REF002",
                    f"product id {product_id} is also used by {by_id[product_id].directory}",
                    files.bitol,
                    "/id",
                    "Give each product a unique id.",
                )
            )
        else:
            by_id[product_id] = product
    contracts = _index_contracts(products, products_files, findings)
    dependencies: list[Dependency] = []
    for product in products:
        _link_ports(product, contracts, dependencies, findings)
        _check_business(product, findings)
    return Model(root, products, contracts, dependencies), findings


def load_model(root: Path) -> tuple[Model, list[Finding]]:
    """Load and resolve every product under ``root``."""
    files, findings = load_products(root)
    model, resolve_findings = resolve(files, root)
    return model, findings + resolve_findings
