"""Read-only views of a product that translators share.

These helpers are part of the translator interface and versioned with it.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

from dpspec.findings import Location
from dpspec.model.resolve import Contract, Product
from dpspec.model.yamldoc import YamlDocument

Json = Any

# Classifications from least to most restrictive (ODCS examples and the
# terraform-aws-lakehouse defaults). Anything else is unknown to the core.
CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")


def as_dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def as_list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


@dataclass(frozen=True)
class Component:
    id: str
    type: str
    document: YamlDocument

    @property
    def spec(self) -> dict[str, Json]:
        return as_dict(as_dict(self.document.data).get("spec"))

    @property
    def applies_to(self) -> list[dict[str, Json]]:
        return [as_dict(t) for t in as_list(as_dict(self.document.data).get("appliesTo"))]

    def location(self, at: str = "") -> Location:
        return self.document.location(at)


def components(product: Product, kind: str | None = None) -> list[Component]:
    """The product's components, optionally of one type, sorted by id."""
    found: list[Component] = []
    for doc in product.files.components:
        data = as_dict(doc.data)
        component_id, component_type = data.get("id"), data.get("type")
        if (
            isinstance(component_id, str)
            and isinstance(component_type, str)
            and (kind is None or component_type == kind)
        ):
            found.append(Component(component_id, component_type, doc))
    return sorted(found, key=lambda c: c.id)


@dataclass(frozen=True)
class SchemaObject:
    contract: Contract
    name: str
    pointer: str
    data: dict[str, Json]

    def properties(self) -> Iterator[tuple[str, dict[str, Json]]]:
        """Top-level properties as (pointer, property)."""
        for index, raw in enumerate(as_list(self.data.get("properties"))):
            yield f"{self.pointer}/properties/{index}", as_dict(raw)

    def location(self, at: str | None = None) -> Location:
        return self.contract.document.location(self.pointer if at is None else at)

    def is_table(self) -> bool:
        """A table: physicalType table or missing. Any other value, even a list, is not."""
        kind = self.data.get("physicalType")
        return kind is None or kind == "table"


def schema_objects(contract: Contract) -> list[SchemaObject]:
    found: list[SchemaObject] = []
    for index, raw in enumerate(as_list(as_dict(contract.document.data).get("schema"))):
        data = as_dict(raw)
        name = data.get("name")
        if isinstance(name, str):
            found.append(SchemaObject(contract, name, f"/schema/{index}", data))
    return found


def owned_contract(product: Product, contract_id: str) -> Contract | None:
    return next((c for c in product.contracts if c.id == contract_id), None)


def port_contract_ids(product: Product, port_names: set[str]) -> set[str]:
    return {p.contract_id for p in product.ports if p.name in port_names and p.contract_id}


def restrictiveness(classification: str | None) -> int | None:
    """Rank in CLASSIFICATIONS, or None for an unknown or missing value."""
    if classification is None or classification not in CLASSIFICATIONS:
        return None
    return CLASSIFICATIONS.index(classification)


def most_restrictive(values: list[str]) -> str:
    """The most restrictive known classification; 'restricted' if any is unknown (FR-066)."""
    if not values or any(restrictiveness(v) is None for v in values):
        return CLASSIFICATIONS[-1]
    return max(values, key=lambda v: CLASSIFICATIONS.index(v))


__all__ = [
    "CLASSIFICATIONS",
    "Component",
    "SchemaObject",
    "as_dict",
    "as_list",
    "components",
    "most_restrictive",
    "owned_contract",
    "port_contract_ids",
    "restrictiveness",
    "schema_objects",
]
