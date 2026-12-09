"""Find product directories and load their documents with positions."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from dpspec.findings import Finding, Location, Severity
from dpspec.model.yamldoc import YamlDocument, YamlLoadError, load_yaml

ODPI_FILE = "product.odpi.yaml"
BITOL_FILE = "product.bitol.yaml"
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "venv"})


class DocKind(StrEnum):
    ODPI = "odpi"
    BITOL = "bitol"
    ODCS = "odcs"
    COMPONENT = "component"
    BINDING = "binding"


@dataclass
class ProductFiles:
    """The documents found in one product directory."""

    directory: str  # repository-relative, "." for the root
    odpi: YamlDocument | None = None
    bitol: YamlDocument | None = None
    contracts: list[YamlDocument] = field(default_factory=list[YamlDocument])
    components: list[YamlDocument] = field(default_factory=list[YamlDocument])
    bindings: list[YamlDocument] = field(default_factory=list[YamlDocument])


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() or "."


def _load(path: Path, root: Path, findings: list[Finding]) -> YamlDocument | None:
    relative = _relative(path, root)
    try:
        return load_yaml(path, relative)
    except YamlLoadError as error:
        findings.append(
            Finding(
                "SCH001",
                Severity.ERROR,
                str(error),
                Location(relative, "", error.line, error.column),
                "Fix the YAML syntax so the file can be parsed.",
            )
        )
        return None


def find_product_dirs(root: Path) -> list[Path]:
    """Return product directories under ``root``, sorted, without nesting."""
    found: list[Path] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        if ODPI_FILE in files or BITOL_FILE in files:
            found.append(Path(current))
            dirs[:] = []  # products do not nest
    return sorted(found)


def load_product(directory: Path, root: Path, findings: list[Finding]) -> ProductFiles:
    product = ProductFiles(_relative(directory, root))
    if (directory / ODPI_FILE).is_file():
        product.odpi = _load(directory / ODPI_FILE, root, findings)
    if (directory / BITOL_FILE).is_file():
        product.bitol = _load(directory / BITOL_FILE, root, findings)
    for pattern, target in (
        ("contracts/*.odcs.yaml", product.contracts),
        ("components/*.component.yaml", product.components),
        ("bindings/*.yaml", product.bindings),
    ):
        for path in sorted(directory.glob(pattern)):
            if (doc := _load(path, root, findings)) is not None:
                target.append(doc)
    for name in (ODPI_FILE, BITOL_FILE):
        if not (directory / name).is_file():
            present = BITOL_FILE if name == ODPI_FILE else ODPI_FILE
            findings.append(
                Finding(
                    "REF001",
                    Severity.ERROR,
                    f"product directory has {present} but no {name}",
                    Location(f"{product.directory}/{present}".removeprefix("./"), "", 1, 1),
                    f"Add {name}; every product needs a business and a technical document.",
                )
            )
    return product


def load_products(root: Path) -> tuple[list[ProductFiles], list[Finding]]:
    """Load every product under ``root``."""
    findings: list[Finding] = []
    products = [load_product(d, root, findings) for d in find_product_dirs(root)]
    return products, findings
