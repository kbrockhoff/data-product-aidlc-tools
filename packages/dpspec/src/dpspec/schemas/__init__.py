"""Access to the vendored official JSON Schemas of the pinned standards.

The files and their checksums are listed in ``official/sources.json`` and are
maintained with ``tools/vendor_schemas.py``. They are never edited by hand.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib.resources import files
from typing import Any, cast

from jsonschema import FormatChecker
from jsonschema.protocols import Validator
from jsonschema.validators import validator_for


class Standard(StrEnum):
    """A standard whose official schema is vendored."""

    ODPI_ODPS = "ODPI ODPS"
    BITOL_ODPS = "Bitol ODPS"
    ODCS = "ODCS"


@dataclass(frozen=True)
class SchemaSource:
    """One entry of the vendored-schema manifest."""

    standard: Standard
    version: str
    path: str
    repository: str
    commit: str
    draft: str
    sha256: str


class SchemaIntegrityError(RuntimeError):
    """A vendored schema file does not match its manifest checksum."""


_OFFICIAL = files("dpspec.schemas").joinpath("official")


@cache
def sources() -> dict[Standard, SchemaSource]:
    """Return the manifest entries, keyed by standard."""
    manifest = cast(
        dict[str, Any], json.loads(_OFFICIAL.joinpath("sources.json").read_text("utf-8"))
    )
    result: dict[Standard, SchemaSource] = {}
    for entry in cast(list[dict[str, str]], manifest["schemas"]):
        source = SchemaSource(
            standard=Standard(entry["standard"]),
            version=entry["version"],
            path=entry["path"],
            repository=entry["repository"],
            commit=entry["commit"],
            draft=entry["draft"],
            sha256=entry["sha256"],
        )
        result[source.standard] = source
    return result


@cache
def official_schema(standard: Standard) -> dict[str, Any]:
    """Return the official schema of ``standard``, after checking its checksum."""
    source = sources()[standard]
    resource = _OFFICIAL
    for part in source.path.split("/"):
        resource = resource.joinpath(part)
    data = resource.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != source.sha256:
        raise SchemaIntegrityError(
            f"{standard} {source.version} schema {source.path} has sha256 {digest},"
            f" expected {source.sha256}"
        )
    schema = cast(dict[str, Any], json.loads(data))
    if schema.get("$schema") != source.draft:
        raise SchemaIntegrityError(
            f"{standard} {source.version} schema declares {schema.get('$schema')},"
            f" expected {source.draft}"
        )
    return schema


def _compile(schema: dict[str, Any]) -> Validator:
    cls = validator_for(schema)
    cls.check_schema(schema)
    return cls(schema, format_checker=FormatChecker())


@cache
def official_validator(standard: Standard) -> Validator:
    """Return a compiled validator for the official schema of ``standard``."""
    return _compile(official_schema(standard))


@cache
def strict_schema(standard: Standard) -> dict[str, Any]:
    """Return the strict profile of ``standard``.

    The profile is generated from the official schema by
    ``tools/build_strict_schemas.py``. It closes objects whose fields the
    standard defines and adds fields defined only in the standard's prose.
    """
    resource = files("dpspec.schemas").joinpath("strict")
    for part in sources()[standard].path.split("/"):
        resource = resource.joinpath(part)
    return cast(dict[str, Any], json.loads(resource.read_text("utf-8")))


@cache
def strict_validator(standard: Standard) -> Validator:
    """Return a compiled validator for the strict profile of ``standard``."""
    return _compile(strict_schema(standard))


__all__ = [
    "SchemaIntegrityError",
    "SchemaSource",
    "Standard",
    "official_schema",
    "official_validator",
    "sources",
    "strict_schema",
    "strict_validator",
]
