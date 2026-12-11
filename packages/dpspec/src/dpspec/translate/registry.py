"""Find installed translators and load only the allowed ones (spec FR-061, FR-068).

Translators register under the ``dpspec.translators`` entry point group. A
translator is loaded only when its name is on the allow list in dpspec.yaml.
When the configuration has no allow list, the first-party translators released
from this repository are allowed, and only when they come from their own
distributions, so a package cannot claim a first-party name to get loaded.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from dpspec.translate.api import INTERFACE_VERSION, Translator

GROUP = "dpspec.translators"
FIRST_PARTY = {"aws-lakehouse": "dpspec-aws-lakehouse", "dbt": "dpspec-dbt"}


class TranslatorError(Exception):
    """A translator cannot be loaded or does not implement the interface."""


@dataclass(frozen=True)
class Installed:
    name: str
    distribution: str | None
    version: str | None
    allowed: bool
    entry_point: EntryPoint


def _distribution(entry: EntryPoint) -> tuple[str | None, str | None]:
    dist: Any = getattr(entry, "dist", None)
    if dist is None:
        return None, None
    return str(dist.metadata["Name"]), str(dist.version)


def is_allowed(name: str, distribution: str | None, allow: list[str] | None) -> bool:
    if allow is not None:
        return name in allow
    expected = FIRST_PARTY.get(name)
    return (
        expected is not None
        and distribution is not None
        and (distribution.replace("_", "-").lower() == expected)
    )


def installed(allow: list[str] | None) -> list[Installed]:
    """Every translator entry point, sorted by name, with whether it may be loaded."""
    found: list[Installed] = []
    for entry in sorted(entry_points(group=GROUP), key=lambda e: (e.name, e.value)):
        distribution, version = _distribution(entry)
        found.append(
            Installed(
                entry.name,
                distribution,
                version,
                is_allowed(entry.name, distribution, allow),
                entry,
            )
        )
    return found


def check(translator: object, name: str) -> Translator:
    """Check that ``translator`` implements the interface version the core speaks."""
    if not isinstance(translator, Translator):
        raise TranslatorError(f"translator {name!r} does not implement dpspec.translate.Translator")
    if translator.name != name:
        raise TranslatorError(f"entry point {name!r} loads a translator named {translator.name!r}")
    if INTERFACE_VERSION not in translator.interface_versions:
        raise TranslatorError(
            f"translator {name!r} supports interface versions"
            f" {list(translator.interface_versions)}, the core speaks {INTERFACE_VERSION}"
        )
    return translator


def load(allow: list[str] | None) -> dict[str, Translator]:
    """Load the allowed translators by name. Never imports a translator that is not allowed."""
    loaded: dict[str, Translator] = {}
    for item in installed(allow):
        if not item.allowed or item.name in loaded:
            continue
        try:
            factory: Any = item.entry_point.load()
            instance: object = factory()
        except Exception as error:  # a broken plugin must not crash the core
            raise TranslatorError(f"translator {item.name!r} failed to load: {error}") from error
        loaded[item.name] = check(instance, item.name)
    return loaded


__all__ = ["FIRST_PARTY", "GROUP", "Installed", "TranslatorError", "check", "installed", "load"]
