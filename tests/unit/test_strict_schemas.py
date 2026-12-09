"""The strict profiles accept the examples and reject unknown nested fields."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from dpspec.schemas import Standard, official_validator, strict_validator

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


def _load_tool(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load(path: str) -> Any:
    return yaml.safe_load((EXAMPLES / path).read_text(encoding="utf-8"))


def test_committed_strict_schemas_are_current() -> None:
    assert _load_tool("build_strict_schemas").main([]) == 0


EXAMPLE_FILES = [
    (path, standard)
    for pattern, standard in (
        ("*/product.odpi.yaml", Standard.ODPI_ODPS),
        ("*/product.bitol.yaml", Standard.BITOL_ODPS),
        ("*/contracts/*.odcs.yaml", Standard.ODCS),
    )
    for path in sorted(EXAMPLES.glob(pattern))
]


@pytest.mark.parametrize(
    ("path", "standard"), EXAMPLE_FILES, ids=lambda v: str(getattr(v, "name", v))
)
def test_example_passes_strict_profile(path: Path, standard: Standard) -> None:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = list(strict_validator(standard).iter_errors(document))
    assert not errors, "\n".join(f"{e.json_path}: {e.message}" for e in errors)


def _at(document: Any, path: tuple[str | int, ...]) -> Any:
    node = document
    for key in path:
        node = node[key]
    return node


# (example file, standard, path to an object in it)
UNKNOWN_FIELD_CASES = [
    ("master-data/product.odpi.yaml", Standard.ODPI_ODPS, ("product",)),
    ("master-data/product.odpi.yaml", Standard.ODPI_ODPS, ("product", "details", "en")),
    ("master-data/product.odpi.yaml", Standard.ODPI_ODPS, ("product", "license", "en")),
    ("master-data/product.bitol.yaml", Standard.BITOL_ODPS, ()),
    ("master-data/product.bitol.yaml", Standard.BITOL_ODPS, ("outputPorts", 0)),
    ("master-data/product.bitol.yaml", Standard.BITOL_ODPS, ("team",)),
    ("master-data/contracts/customer-360.odcs.yaml", Standard.ODCS, ("schema", 0)),
    (
        "master-data/contracts/customer-360.odcs.yaml",
        Standard.ODCS,
        ("schema", 0, "properties", 0),
    ),
    ("master-data/contracts/customer-360.odcs.yaml", Standard.ODCS, ("slaProperties", 0)),
]


@pytest.mark.parametrize(("path", "standard", "location"), UNKNOWN_FIELD_CASES)
def test_strict_profile_rejects_unknown_field(
    path: str, standard: Standard, location: tuple[str | int, ...]
) -> None:
    document = copy.deepcopy(_load(path))
    _at(document, location)["dpspecMisspelledField"] = "x"
    errors = list(strict_validator(standard).iter_errors(document))
    assert errors, f"strict profile accepted an unknown field at {location}"


def test_strict_profile_finds_more_than_official_schema() -> None:
    """At least one case above is accepted by the official schema."""
    accepted = 0
    for path, standard, location in UNKNOWN_FIELD_CASES:
        document = copy.deepcopy(_load(path))
        _at(document, location)["dpspecMisspelledField"] = "x"
        if not list(official_validator(standard).iter_errors(document)):
            accepted += 1
    assert accepted > 0


def test_odpi_license_must_be_keyed_by_language() -> None:
    document = copy.deepcopy(_load("master-data/product.odpi.yaml"))
    license_ = document["product"]["license"]
    document["product"]["license"] = license_["en"]
    assert list(strict_validator(Standard.ODPI_ODPS).iter_errors(document))


def test_free_form_custom_properties_stay_open() -> None:
    document = copy.deepcopy(_load("master-data/contracts/customer-360.odcs.yaml"))
    document.setdefault("customProperties", []).append(
        {"property": "dpspecExample", "value": {"any": {"nested": ["shape"]}}}
    )
    assert not list(strict_validator(Standard.ODCS).iter_errors(document))
