"""ACC rules: access policy references (spec FR-008, FR-024, FR-025).

Fine-grained policies are defined with authorization-sdlc-tools and stored in
the product repository. dpspec treats them as opaque files: it checks that
each referenced file exists, and reports that their contents were not
validated, because authorization-sdlc-tools is not implemented yet.
"""

from __future__ import annotations

from typing import Any, cast

from dpspec.findings import Finding, Severity
from dpspec.model.resolve import Model

Json = Any


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def check(model: Model) -> list[Finding]:
    findings: list[Finding] = []
    root = model.root.resolve()
    for product in model.products:
        base = model.root / product.directory
        referenced = 0
        first = None
        for doc in product.files.components:
            data = _dict(doc.data)
            if data.get("type") != "accessPolicy":
                continue
            for index, raw in enumerate(_list(_dict(data.get("spec")).get("policies"))):
                path = _dict(raw).get("path")
                if not isinstance(path, str):
                    continue
                at = f"/spec/policies/{index}/path"
                target = (base / path).resolve()
                if not target.is_relative_to(root) or not target.is_file():
                    findings.append(
                        Finding(
                            "ACC001",
                            Severity.ERROR,
                            f"access policy file {path!r} does not exist in the product repository",
                            doc.location(at),
                            "Add the policy definition or correct the path, relative to the"
                            " product directory.",
                        )
                    )
                    continue
                referenced += 1
                first = first or doc.location(at)
        if referenced:
            findings.append(
                Finding(
                    "ACC100",
                    Severity.WARNING,
                    f"{referenced} access policy file(s) were not validated:"
                    " authorization-sdlc-tools is not available",
                    first,
                    "Validate the policies with authorization-sdlc-tools when it is available.",
                )
            )
    return findings
