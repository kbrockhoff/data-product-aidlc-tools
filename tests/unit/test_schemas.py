"""The vendored official schemas load, match their checksums, and accept the examples."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from dpspec.schemas import Standard, official_schema, official_validator, sources

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


def _standard_for(path: Path) -> Standard:
    if path.name == "product.odpi.yaml":
        return Standard.ODPI_ODPS
    if path.name == "product.bitol.yaml":
        return Standard.BITOL_ODPS
    return Standard.ODCS


def test_manifest_lists_each_standard_once() -> None:
    assert set(sources()) == set(Standard)


@pytest.mark.parametrize("standard", list(Standard))
def test_official_schema_is_valid_and_pinned(standard: Standard) -> None:
    official_validator(standard)
    assert official_schema(standard)["$schema"] == sources()[standard].draft


EXAMPLE_FILES = sorted(EXAMPLES.glob("*/product.*.yaml")) + sorted(
    EXAMPLES.glob("*/contracts/*.odcs.yaml")
)


def test_examples_exist() -> None:
    assert len(EXAMPLE_FILES) == 24


@pytest.mark.parametrize("path", EXAMPLE_FILES, ids=lambda p: str(p.relative_to(EXAMPLES)))
def test_example_passes_official_schema(path: Path) -> None:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = sorted(
        official_validator(_standard_for(path)).iter_errors(document), key=lambda e: e.json_path
    )
    assert not errors, "\n".join(f"{e.json_path}: {e.message}" for e in errors)
