"""Sample third-party dpspec translator: a Markdown data dictionary.

It uses only the public translator interface (``dpspec.translate``) and is
found through the ``dpspec.translators`` entry point, like any other
translator. dpspec loads it only when ``data-dictionary`` is on the allow list.
"""

from __future__ import annotations

from typing import Any

from dpspec.translate import (
    INTERFACE_VERSION,
    Category,
    CoverageEntry,
    Feature,
    Status,
    TranslationInput,
    TranslationResult,
)
from dpspec.translate.helpers import schema_objects

Json = Any


def _cell(value: Json) -> str:
    return "" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


BINDING_SCHEMA: dict[str, Json] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"title": {"type": "string"}},
}


class DataDictionary:
    name: str = "data-dictionary"
    version: str = "0.3.0"
    interface_versions: tuple[int, ...] = (INTERFACE_VERSION,)
    binding_schema: dict[str, Json] = BINDING_SCHEMA
    features: tuple[Feature, ...] = (
        Feature("dictionary", Category.SCHEMA, "One Markdown table per output schema object"),
    )

    def translate(self, request: TranslationInput) -> TranslationResult:
        product = request.product
        title = request.binding.settings.get("title") or f"Data dictionary: {product.directory}"
        lines = [f"# {title}", ""]
        coverage: list[CoverageEntry] = []
        for port in product.ports:
            if port.kind != "output" or port.contract is None:
                continue
            contract = port.contract
            for obj in schema_objects(contract):
                lines += [
                    f"## {obj.name} ({contract.name} {contract.version}, port {port.name})",
                    "",
                    "| Column | Type | Required | Classification | Description |",
                    "| --- | --- | --- | --- | --- |",
                ]
                for _, prop in obj.properties():
                    lines.append(
                        "| "
                        + " | ".join(
                            _cell(v)
                            for v in (
                                prop.get("name"),
                                prop.get("logicalType"),
                                "yes" if prop.get("required") is True else "no",
                                prop.get("classification"),
                                prop.get("description"),
                            )
                        )
                        + " |"
                    )
                lines.append("")
                coverage.append(
                    CoverageEntry(
                        f"dictionary of {obj.name}",
                        Category.SCHEMA,
                        Status.TRANSLATED,
                        obj.location(),
                    )
                )
        return TranslationResult({"dictionary.md": "\n".join(lines).encode()}, coverage)
