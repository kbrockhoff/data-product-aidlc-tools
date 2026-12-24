"""Products a change affects, so CI tests only those (spec FR-072).

A product is changed when any file under its directory differs from the base
ref, including fixtures, policies, transformation code, and generated output,
or when a file its components point to elsewhere in the repository changes:
transformation code (``spec.code.path``) and access policies
(``spec.policies[].path``). An access policy is an authztools project: its
``authztools.yaml`` names the schema, policies, entities and target configs,
so any file under the directory of that configuration counts, and so does
each file it names elsewhere, such as a shared ``../shared/entities.json``.
A product is affected when it is changed or consumes, directly or through
other products, a contract of an affected product. A change to dpspec.yaml
affects every product; other files outside product directories, such as a
README or CI configuration, affect none.
"""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any, cast

from dpspec.authz import AuthzError, load_project
from dpspec.config import CONFIG_FILE
from dpspec.diff.base import changed_files
from dpspec.model.resolve import Model

Json = Any


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _referenced(model: Model) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Root-relative files and policy directories -> products whose components point to them."""
    files: dict[str, set[str]] = {}
    directories: dict[str, set[str]] = {}
    for product in model.products:
        for doc in product.files.components:
            spec = _dict(_dict(doc.data).get("spec"))
            code = _dict(spec.get("code")).get("path")
            policies = [_dict(p).get("path") for p in _list(spec.get("policies"))]
            for path in [code, *policies]:
                if not isinstance(path, str):
                    continue
                relative = posixpath.normpath(posixpath.join(product.directory, path))
                files.setdefault(relative, set()).add(product.directory)
                if path in policies:
                    directory = posixpath.dirname(relative) or "."
                    directories.setdefault(directory, set()).add(product.directory)
                    for named in _project_inputs(model.root, relative):
                        files.setdefault(named, set()).add(product.directory)
    return files, directories


def _project_inputs(root: Path, config: str) -> list[str]:
    """Root-relative files an authztools project names, inside the repository."""
    try:
        project = load_project(root / config)
    except AuthzError:
        return []
    base = root.resolve()
    found: list[str] = []
    for path in project.inputs():
        try:
            found.append(path.resolve().relative_to(base).as_posix())
        except ValueError:
            continue  # outside the repository: no change can show it
    return found


def _under(path: str, directory: str) -> bool:
    return directory == "." or path.startswith(directory + "/")


def affected_products(root: Path, base: str, model: Model) -> set[str]:
    """Directories of the products affected by changes since ``base``.

    Raises DiffError when ``base`` cannot be resolved.
    """
    directories = sorted((p.directory for p in model.products), key=len, reverse=True)
    referenced, policy_directories = _referenced(model)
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
        for directory, products in policy_directories.items():
            if _under(path, directory):
                changed |= products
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
