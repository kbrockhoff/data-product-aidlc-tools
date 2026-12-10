"""Products a change affects, so CI tests only those (spec FR-072).

A product is changed when any file under its directory differs from the base
ref, including fixtures, policies, transformation code, and generated output.
A product is affected when it is changed or consumes, directly or through
other products, a contract of an affected product. A change to dpspec.yaml
affects every product; other files outside product directories, such as a
README or CI configuration, affect none.
"""

from __future__ import annotations

from pathlib import Path

from dpspec.config import CONFIG_FILE
from dpspec.diff.base import changed_files
from dpspec.model.resolve import Model


def affected_products(root: Path, base: str, model: Model) -> set[str]:
    """Directories of the products affected by changes since ``base``.

    Raises DiffError when ``base`` cannot be resolved.
    """
    directories = sorted((p.directory for p in model.products), key=len, reverse=True)
    changed: set[str] = set()
    for path in changed_files(root, base, spec_only=False):
        owner = next(
            (d for d in directories if d == "." or path == d or path.startswith(d + "/")), None
        )
        if path == CONFIG_FILE:
            return set(directories)
        if owner is not None:
            changed.add(owner)
    affected = set(changed)
    while True:
        more = {
            dep.consumer
            for dep in model.dependencies
            if dep.producer in affected and dep.consumer not in affected
        }
        if not more:
            return affected
        affected |= more


__all__ = ["affected_products"]
