"""Components and bindings: schemas, links, and secrets (spec FR-004 to FR-009, FR-017).

The technical layer links a component with an ``authoritativeDefinitions``
entry of type ``dpspecComponent`` whose ``url`` is ``dpspec:`` followed by the
component file's path relative to the product directory, for example
``dpspec:components/orders-transform.component.yaml``. The scheme keeps the url
a valid absolute URI, as the standards' schemas require. A plain relative path
is also accepted. The business layer never links components.
"""

from __future__ import annotations

import json
import re
from functools import cache
from importlib.resources import files
from pathlib import PurePosixPath
from typing import Any, cast

from jsonschema import Draft202012Validator, FormatChecker

from dpspec.findings import Finding, Severity
from dpspec.model.resolve import Model, Product
from dpspec.model.yamldoc import YamlDocument, escape, pointer

Json = Any
LINK_TYPE = "dpspecComponent"
LINK_SCHEME = "dpspec:"

SECRET_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|private[_-]?key|credential)", re.I
)
SECRET_VALUE = re.compile(
    r"(AKIA|ASIA)[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{36}"
)
REFERENCE = re.compile(
    r"^(arn:aws[a-z-]*:secretsmanager:|arn:aws[a-z-]*:ssm:|aws-ssm:|vault:|env:|gcp-sm:|azure-kv:|op://|\$\{)"
)


@cache
def _validator(name: str) -> Any:
    schema = json.loads(files("dpspec.schemas").joinpath(f"{name}/v1.json").read_text("utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _error(rule: str, message: str, doc: YamlDocument, at: str, fix: str | None) -> Finding:
    return Finding(rule, Severity.ERROR, message, doc.location(at), fix)


def _schema(doc: YamlDocument, name: str, rule: str, what: str) -> list[Finding]:
    findings: list[Finding] = []
    errors: list[Any] = list(_validator(name).iter_errors(doc.data))
    for error in sorted(errors, key=lambda e: [str(p) for p in e.absolute_path]):
        at = pointer(*error.absolute_path)
        findings.append(
            _error(rule, f"{what}: {str(error.message)[:300]}", doc, at, f"Match {name}/v1.json.")
        )
    return findings


def links(node: Json, at: str = "") -> list[tuple[str, str]]:
    """(pointer, url) of every dpspecComponent authoritative definition in a document."""
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        mapping = cast(dict[str, Json], node)
        for index, raw in enumerate(_list(mapping.get("authoritativeDefinitions"))):
            entry = _dict(raw)
            if entry.get("type") == LINK_TYPE and isinstance(entry.get("url"), str):
                found.append((f"{at}/authoritativeDefinitions/{index}", cast(str, entry["url"])))
        for key, value in mapping.items():
            if key != "authoritativeDefinitions":
                found += links(value, at + "/" + escape(key))
    elif isinstance(node, list):
        for index, value in enumerate(cast(list[Json], node)):
            found += links(value, f"{at}/{index}")
    return found


def _relative(doc: YamlDocument, product: Product) -> str:
    prefix = "" if product.directory == "." else product.directory + "/"
    return doc.path.removeprefix(prefix)


def _targets(doc: YamlDocument) -> list[tuple[str, dict[str, Json]]]:
    data = _dict(doc.data)
    spec = _dict(data.get("spec"))
    found: list[tuple[str, dict[str, Json]]] = []
    for index, raw in enumerate(_list(data.get("appliesTo"))):
        found.append((f"/appliesTo/{index}", _dict(raw)))
    for key in ("inputs", "outputs", "dependsOn"):
        for index, raw in enumerate(_list(spec.get(key))):
            found.append((f"/spec/{key}/{index}", _dict(raw)))
    trigger = _dict(spec.get("trigger"))
    for index, raw in enumerate(_list(trigger.get("onChange"))):
        found.append((f"/spec/trigger/onChange/{index}", _dict(raw)))
    return found


def _check_targets(product: Product, doc: YamlDocument, ids: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    ports = {p.name for p in product.ports}
    contracts = {p.contract_id: p.contract for p in product.ports if p.contract_id}
    for at, target in _targets(doc):
        port, contract_id = target.get("port"), target.get("contractId")
        if isinstance(port, str) and port not in ports:
            findings.append(
                _error(
                    "REF016",
                    f"component names unknown port {port!r}",
                    doc,
                    at + "/port",
                    "Use the name of a port in product.bitol.yaml.",
                )
            )
        if isinstance(contract_id, str):
            if contract_id not in contracts:
                findings.append(
                    _error(
                        "REF016",
                        f"component names contract {contract_id}, which no port uses",
                        doc,
                        at + "/contractId",
                        "Use the contractId of one of the product's ports.",
                    )
                )
            elif (contract := contracts[contract_id]) is not None and isinstance(
                target.get("object"), str
            ):
                names = {
                    _dict(o).get("name") for o in _list(_dict(contract.document.data).get("schema"))
                }
                if target["object"] not in names:
                    findings.append(
                        _error(
                            "REF016",
                            f"contract {contract_id} has no schema object {target['object']!r}",
                            doc,
                            at + "/object",
                            "Use the name of a schema object in the contract.",
                        )
                    )
    for index, run in enumerate(_list(_dict(_dict(doc.data).get("spec")).get("runs"))):
        if run not in ids:
            findings.append(
                _error(
                    "REF016",
                    f"schedule runs unknown component {run!r}",
                    doc,
                    f"/spec/runs/{index}",
                    "Use the id of a transformation component.",
                )
            )
    return findings


def _secrets(doc: YamlDocument) -> list[Finding]:
    findings: list[Finding] = []

    def walk(node: Json, at: str, key: str) -> None:
        if isinstance(node, dict):
            for name, value in cast(dict[str, Json], node).items():
                walk(value, at + "/" + escape(name), name)
        elif isinstance(node, list):
            for index, value in enumerate(cast(list[Json], node)):
                walk(value, f"{at}/{index}", key)
        elif (
            isinstance(node, str)
            and not REFERENCE.match(node)
            and (
                SECRET_VALUE.search(node)
                or (SECRET_KEY.search(key) and node and at.split("/")[1:2] != ["secretRefs"])
            )
        ):
            findings.append(
                _error(
                    "NEU006",
                    f"binding value at {at} looks like a secret",
                    doc,
                    at,
                    "Store the secret in a secret store and put a reference under secretRefs.",
                )
            )

    walk(doc.data, "", "")
    return findings


COMPONENT_TEXT = re.compile(r"(^|[\s/:])components/[^\s]+\.component\.ya?ml\b")


def _component_mentions(node: Json, at: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, str) and COMPONENT_TEXT.search(node):
        found.append(at)
    elif isinstance(node, dict):
        for key, value in cast(dict[str, Json], node).items():
            found += _component_mentions(value, at + "/" + escape(key))
    elif isinstance(node, list):
        for index, value in enumerate(cast(list[Json], node)):
            found += _component_mentions(value, f"{at}/{index}")
    return found


def _business(odpi: YamlDocument) -> list[Finding]:
    places = {at for at, _ in links(odpi.data)} | set(_component_mentions(odpi.data))
    return [
        _error(
            "LAY011",
            "the business document refers to a delivery component; only the technical layer may",
            odpi,
            at,
            "Remove the reference; link components from product.bitol.yaml or a contract.",
        )
        for at in sorted(places)
    ]


def check(model: Model) -> list[Finding]:
    findings: list[Finding] = []
    for product in model.products:
        files_ = product.files
        by_path = {_relative(doc, product): doc for doc in files_.components}
        ids: dict[str, YamlDocument] = {}
        transformations: set[str] = set()
        for doc in files_.components:
            findings += _schema(doc, "data-component", "SCH003", "component")
            data = _dict(doc.data)
            component_id = data.get("id")
            if isinstance(component_id, str):
                if component_id in ids:
                    findings.append(
                        _error(
                            "REF017",
                            f"component id {component_id!r} is also used by"
                            f" {ids[component_id].path}",
                            doc,
                            "/id",
                            "Give each component a unique id.",
                        )
                    )
                else:
                    ids[component_id] = doc
                if data.get("type") == "transformation":
                    transformations.add(component_id)
        for doc in files_.bindings:
            findings += _schema(doc, "binding", "SCH004", "binding")
            findings += _secrets(doc)
        if files_.odpi is not None:
            findings += _business(files_.odpi)
        linked: set[str] = set()
        technical = [d for d in (files_.bitol, *(c.document for c in product.contracts)) if d]
        for doc in technical:
            for at, url in links(doc.data):
                path = str(PurePosixPath(url.removeprefix(LINK_SCHEME)))
                if path in by_path:
                    linked.add(path)
                else:
                    findings.append(
                        _error(
                            "REF013",
                            f"component {url!r} does not exist in this product",
                            doc,
                            at + "/url",
                            "Set url to dpspec:components/<name>.component.yaml"
                            " for an existing component.",
                        )
                    )
        for path, doc in sorted(by_path.items()):
            if path not in linked:
                findings.append(
                    Finding(
                        "REF014",
                        Severity.WARNING,
                        "component is not linked from product.bitol.yaml or a contract",
                        doc.location(""),
                        f"Add an authoritativeDefinitions entry with type {LINK_TYPE}"
                        f" and url {LINK_SCHEME}{path}.",
                    )
                )
            findings += _check_targets(product, doc, transformations)
            spec = _dict(_dict(doc.data).get("spec"))
            code = _dict(spec.get("code")).get("path")
            if isinstance(code, str):
                base = model.root / product.directory
                target = (base / code).resolve()
                inside = target.is_relative_to(model.root.resolve())
                if not inside or not target.exists():
                    findings.append(
                        _error(
                            "REF015",
                            f"transformation code {code!r} does not exist"
                            + ("" if inside else " inside the repository"),
                            doc,
                            "/spec/code/path",
                            "Point code.path at the transformation code, relative to the product.",
                        )
                    )
    return findings


__all__ = ["LINK_TYPE", "check", "links"]
