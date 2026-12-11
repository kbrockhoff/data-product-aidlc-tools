"""Products a change affects, so CI tests only those (spec FR-072).

A product is changed when any file under its directory differs from the base
ref, including fixtures, policies, transformation code, and generated output,
or when a file its components point to elsewhere in the repository changes:
transformation code (``spec.code.path``) and access policies
(``spec.policies[].path``).
A product is affected when it is changed or consumes, directly or through
other products, a contract of an affected product. A change to dpspec.yaml
affects every product; other files outside product directories, such as a
README or CI configuration, affect none.
"""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any, cast

from dpspec.config import CONFIG_FILE
from dpspec.diff.base import changed_files
from dpspec.model.resolve import Model

Json = Any


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _referenced_files(model: Model) -> dict[str, set[str]]:
    """Root-relative file -> products whose components point to it."""
    found: dict[str, set[str]] = {}
    for product in model.products:
        for doc in product.files.components:
            spec = _dict(_dict(doc.data).get("spec"))
            paths = [_dict(spec.get("code")).get("path")]
            paths += [_dict(p).get("path") for p in _list(spec.get("policies"))]
            for path in paths:
                if isinstance(path, str):
                    relative = posixpath.normpath(posixpath.join(product.directory, path))
                    found.setdefault(relative, set()).add(product.directory)
    return found


def affected_products(root: Path, base: str, model: Model) -> set[str]:
    """Directories of the products affected by changes since ``base``.

    Raises DiffError when ``base`` cannot be resolved.
    """
    directories = sorted((p.directory for p in model.products), key=len, reverse=True)
    referenced = _referenced_files(model)
    changed: set[str] = set()
    for path in changed_files(root, base, spec_only=False):
        if path == CONFIG_FILE:
            return set(directories)
        owner = next(
            (d for d in directories if d == "." or path == d or path.startswith(d + "/")), None
        )
        if owner is not None:
            changed.add(owner)
        changed |= referenced.get(path, set())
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
