"""`dpspec init`: scaffold a product whose documents pass lint (spec FR-035)."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

ODPI = """\
# Business-facing product (ODPI ODPS 4.2). Endpoints and authentication are
# added from the platform binding when the product is published.
schema: https://opendataproducts.org/v4.2/schema/odps.yaml
version: "4.2"
product:
  details:
    en:
      name: {name}
      productID: {slug}
      visibility: organisation
      status: development
      type: dataset
      productVersion: 0.1.0
      valueProposition: TODO - state the value this product gives its consumers.
      description: TODO - describe what the product contains and how to use it.
  contract:
    default:
      id: {contract_id}
      type: ODCS
      contractVersion: 0.1.0
  dataAccess:
    default:
      name:
        en: {table_name}
      description:
        en: TODO - describe what consumers get through this access profile.
      outputPortType: SQL
      contract:
        $ref: '#/product/contract/default'
"""

BITOL = """\
# Technical product (Bitol ODPS 1.1.0). Endpoints come from the platform binding.
apiVersion: v1.1.0
kind: DataProduct
id: {slug}
name: {name}
version: 0.1.0
status: draft
domain: {domain}

description:
  purpose: TODO - state what the product is for.

outputPorts:
  - name: {slug}-table
    description: TODO - describe the data behind this port.
    type: SQL
    version: 0.1.0
    contractId: {contract_id}

team:
  name: {domain}
  members:
    - username: {owner}
      role: owner
"""

ODCS = """\
# Data contract (ODCS 3.2.0). Servers are added from the platform binding.
apiVersion: v3.2.0
kind: DataContract
id: {contract_id}
name: {name}
version: 0.1.0
status: draft
domain: {domain}

description:
  purpose: TODO - state what this contract guarantees.

schema:
  - name: {table}
    logicalType: object
    physicalType: table
    description: TODO - describe one row of this table.
    properties:
      - name: {table}_id
        logicalType: string
        primaryKey: true
        primaryKeyPosition: 1
        required: true
        classification: internal
        description: TODO - describe the identifier.
"""

SLUG = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


class ScaffoldError(ValueError):
    pass


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not SLUG.match(slug):
        raise ScaffoldError(f"cannot make a product id from {name!r}; start it with a letter")
    return slug


def _quote(value: str) -> str:
    """Return a YAML scalar for user-supplied text. A JSON string is valid YAML."""
    return json.dumps(value, ensure_ascii=False)


def scaffold(
    directory: Path,
    name: str,
    *,
    owner: str = "owner@example.com",
    domain: str = "TODO",
    contract_id: str | None = None,
) -> list[Path]:
    """Write a new product into ``directory``. Return the files written."""
    if directory.exists() and any(directory.iterdir()):
        raise ScaffoldError(f"{directory} exists and is not empty")
    slug = slugify(name)
    values = {
        "name": _quote(name),
        "table_name": _quote(f"{name} table"),
        "slug": slug,
        "domain": _quote(domain),
        "owner": _quote(owner),
        "contract_id": contract_id or str(uuid.uuid4()),
        "table": slug.replace("-", "_"),
    }
    files = {
        directory / "product.odpi.yaml": ODPI,
        directory / "product.bitol.yaml": BITOL,
        directory / "contracts" / f"{slug}.odcs.yaml": ODCS,
    }
    for path, template in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template.format(**values), encoding="utf-8")
    return list(files)
