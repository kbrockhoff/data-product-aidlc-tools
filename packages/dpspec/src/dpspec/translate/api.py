"""The interface between the core and translators (spec FR-060 to FR-066).

A translator is a plugin found through the ``dpspec.translators`` entry point
group. The entry point names a zero-argument callable, usually the class, that
returns an object implementing :class:`Translator`.

The core, not the translator, validates the binding settings against the
translator's ``binding_schema``, adds file headers (FR-063), gates on coverage
(FR-065), stages the output, and compares it for ``translate --check``
(FR-067). A translator only turns one product and one binding into files and
coverage entries, and must be deterministic (FR-062).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from dpspec.findings import Location
from dpspec.model.resolve import Model, Product
from dpspec.model.yamldoc import YamlDocument

# Version of this interface. A translator lists the versions it supports.
INTERFACE_VERSION = 1

Json = Any


class Status(StrEnum):
    """How a target expresses a specified feature (FR-064)."""

    TRANSLATED = "translated"
    APPROXIMATED = "approximated"
    UNSUPPORTED = "unsupported"


class Category(StrEnum):
    """Feature categories. Unsupported ACCESS, CLASSIFICATION, and RETENTION fail (FR-065)."""

    ACCESS = "access"
    CLASSIFICATION = "classification"
    RETENTION = "retention"
    SCHEMA = "schema"
    QUALITY = "quality"
    SCHEDULE = "schedule"
    TRANSFORMATION = "transformation"
    STORAGE = "storage"
    OBSERVABILITY = "observability"
    OTHER = "other"


FAIL_CLOSED = frozenset({Category.ACCESS, Category.CLASSIFICATION, Category.RETENTION})


@dataclass(frozen=True)
class Feature:
    """Something a translator can express, listed by ``dpspec targets`` (FR-068)."""

    name: str
    category: Category
    description: str


@dataclass(frozen=True)
class CoverageEntry:
    """How one specified feature at one location was translated (FR-064)."""

    feature: str
    category: Category
    status: Status
    location: Location | None
    reason: str = ""

    def fails(self) -> bool:
        return self.status is Status.UNSUPPORTED and self.category in FAIL_CLOSED


@dataclass(frozen=True)
class Binding:
    """A bindings/*.yaml document for one target and environment."""

    target: str
    environment: str
    settings: dict[str, Json]
    secret_refs: dict[str, str]
    document: YamlDocument


@dataclass(frozen=True)
class TranslationInput:
    """A validated, resolved product and the binding to translate it with (FR-060)."""

    model: Model
    product: Product
    binding: Binding


@dataclass
class TranslationResult:
    # Output path relative to the output directory (POSIX, no '..') -> content.
    files: dict[str, bytes] = field(default_factory=dict[str, bytes])
    coverage: list[CoverageEntry] = field(default_factory=list[CoverageEntry])


@runtime_checkable
class Translator(Protocol):
    name: str  # matches Binding.target, for example "aws-lakehouse"
    version: str  # the translator package version
    interface_versions: tuple[int, ...]  # INTERFACE_VERSION values it supports
    binding_schema: dict[str, Json]  # JSON Schema (draft 2020-12) for Binding.settings
    features: tuple[Feature, ...]

    def translate(self, request: TranslationInput) -> TranslationResult: ...


__all__ = [
    "FAIL_CLOSED",
    "INTERFACE_VERSION",
    "Binding",
    "Category",
    "CoverageEntry",
    "Feature",
    "Status",
    "TranslationInput",
    "TranslationResult",
    "Translator",
]
