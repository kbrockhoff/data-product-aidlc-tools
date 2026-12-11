"""Package metadata for PyPI (FR-074)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = sorted(p.parent for p in (ROOT / "packages").glob("*/pyproject.toml"))


@pytest.mark.parametrize("package", PACKAGES, ids=lambda p: p.name)
def test_package_is_ready_for_pypi(package: Path) -> None:
    project = tomllib.loads((package / "pyproject.toml").read_text("utf-8"))["project"]
    assert project["readme"] == "README.md" and (package / "README.md").is_file()
    assert project["license"] == "Apache-2.0" and project["license-files"] == ["LICENSE"]
    assert (package / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert project["classifiers"] and project["keywords"]
    assert {"Homepage", "Documentation", "Changelog", "Issues"} <= set(project["urls"])
    readme = (package / "README.md").read_text("utf-8")
    assert "](../" not in readme and "](./" not in readme  # PyPI cannot resolve relative links
