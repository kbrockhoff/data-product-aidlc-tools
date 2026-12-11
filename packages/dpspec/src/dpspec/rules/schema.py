"""SCH002 and STR001: official schema and strict profile validation (spec FR-016)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, cast

from jsonschema import exceptions
from jsonschema.exceptions import ValidationError

from dpspec.findings import Finding, Severity
from dpspec.model.loader import ProductFiles
from dpspec.model.yamldoc import YamlDocument, pointer
from dpspec.schemas import Standard, official_validator, strict_validator

UNEXPECTED = re.compile(r"'([^']+)' (?:was|were) unexpected|\('([^']+)'")
MAX_MESSAGE = 300


def documents(product: ProductFiles) -> Iterator[tuple[YamlDocument, Standard]]:
    if product.odpi is not None:
        yield product.odpi, Standard.ODPI_ODPS
    if product.bitol is not None:
        yield product.bitol, Standard.BITOL_ODPS
    for contract in product.contracts:
        yield contract, Standard.ODCS


def _specific(error: ValidationError) -> ValidationError:
    if error.validator in ("anyOf", "oneOf") and error.context:
        module: Any = exceptions
        match: Any = module.best_match(error.context)
        return cast(ValidationError, match)
    return error


def _pointer(error: ValidationError) -> str:
    at = pointer(*error.absolute_path)
    if error.validator in ("unevaluatedProperties", "additionalProperties"):
        match = UNEXPECTED.search(error.message)
        if match:
            return at + pointer(match.group(1) or match.group(2))
    return at


def _message(error: ValidationError) -> str:
    message = error.message
    return message if len(message) <= MAX_MESSAGE else message[: MAX_MESSAGE - 1] + "…"


def _errors(doc: YamlDocument, standard: Standard, strict: bool) -> list[ValidationError]:
    validator = strict_validator(standard) if strict else official_validator(standard)
    return [_specific(e) for e in validator.iter_errors(doc.data)]


def check_document(doc: YamlDocument, standard: Standard) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for error in _errors(doc, standard, strict=False):
        at = _pointer(error)
        seen.add((at, error.message))
        findings.append(
            Finding(
                "SCH002",
                Severity.ERROR,
                f"{standard} {_message(error)}",
                doc.location(at),
                "Correct the value so it matches the standard's schema.",
            )
        )
    for error in _errors(doc, standard, strict=True):
        at = _pointer(error)
        if (at, error.message) in seen:
            continue
        findings.append(
            Finding(
                "STR001",
                Severity.ERROR,
                f"{standard} strict profile: {_message(error)}",
                doc.location(at),
                "Remove or rename the field; check its spelling against the standard.",
            )
        )
    return findings


def check(products: list[ProductFiles]) -> list[Finding]:
    return [f for p in products for doc, std in documents(p) for f in check_document(doc, std)]
