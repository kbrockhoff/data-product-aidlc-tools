"""dpspec translator for terraform-aws-lakehouse (spec FR-069, plan "AWS lakehouse translator").

The output is a Terraform module. The caller passes it two outputs of
terraform-aws-lakehouse and does not change that module::

    module "customer_360_tables" {
      source            = "./master-data/generated/aws-lakehouse/dev"
      tenant            = module.lakehouse.tenants["customers"]
      lf_tag_vocabulary = module.lakehouse.lf_tag_vocabulary
    }

For each schema object behind an Iceberg storage component it writes one
``aws_s3tables_table`` with the Iceberg schema, snapshot expiry, and lifecycle
guards (research R3), and ``aws_lakeformation_resource_lf_tag`` (singular)
assignments that follow the module's labeling contract: every column gets a
sensitivity and every regulation tag, and the table gets the most restrictive
values.

When the product's access policy is an authztools project with a
``lakeformation`` target, authztools owns the LF-Tags, tag assignments, and
grants of the contract's tables (research R4, decision D4). Two writers of the
same assignments would overwrite each other, so those tables get no LF-tags
here; lint checks the policy's entity snapshot against the contract instead.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from dpspec.authz import AuthzError, load_project
from dpspec.findings import Location
from dpspec.model.resolve import Contract
from dpspec.translate import (
    INTERFACE_VERSION,
    Category,
    CoverageEntry,
    Feature,
    Status,
    TranslationInput,
    TranslationResult,
)
from dpspec.translate.helpers import (
    CLASSIFICATIONS,
    Component,
    SchemaObject,
    as_dict,
    as_list,
    components,
    owned_contract,
    port_contract_ids,
    schema_objects,
)

Json = Any

try:
    __version__ = version("dpspec-aws-lakehouse")
except PackageNotFoundError:  # pragma: no cover - running from a source tree
    __version__ = "0.1.0"

DEFAULT_REGULATIONS = ("gdpr", "hipaa", "pci_dss")  # module governance_config default
SECONDS = {
    "second": 1,
    "minute": 60,
    "hour": 3600,
    "day": 86400,
    "week": 604800,
    "month": 2629800,
    "year": 31557600,
}
PRIMITIVE = re.compile(
    r"^(boolean|int|long|float|double|date|time|timestamp|timestamptz|string|uuid|binary"
    r"|decimal\(\s*\d+\s*,\s*\d+\s*\)|fixed\(\s*\d+\s*\))$"
)
NAME = re.compile(r"[^a-z0-9_]")

BINDING_SCHEMA: dict[str, Json] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["tenant"],
    "properties": {
        "tenant": {
            "description": "Tenant name in terraform-aws-lakehouse; also the namespace.",
            "type": "string",
            "pattern": "^[a-z][a-z0-9_-]*$",
        },
        "namePrefix": {"description": "The module's name_prefix.", "type": "string"},
        "region": {"type": "string"},
        "accountId": {"type": "string", "pattern": "^[0-9]{12}$"},
        "zones": {
            "description": "Storage component zone -> module zone. Default: the same name.",
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "sensitivityValues": {
            "description": "The module's sensitivity_values, least to most sensitive.",
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "uniqueItems": True,
        },
        "classificationMap": {
            "description": "ODCS classification -> sensitivity value. Default: identity.",
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "regulations": {
            "description": "The module's regulation_values.",
            "type": "array",
            "items": {"type": "string"},
            "uniqueItems": True,
        },
        "domain": {"description": "Value for the <prefix>-domain table tag.", "type": "string"},
    },
}

FEATURES = (
    Feature("table", Category.STORAGE, "Iceberg table per schema object (aws_s3tables_table)"),
    Feature("columns", Category.SCHEMA, "Primitive columns with Iceberg types and required"),
    Feature(
        "classification",
        Category.CLASSIFICATION,
        "Column and table <prefix>-sensitivity LF-tags from ODCS classification; none when an"
        " authztools Lake Formation target owns the tables (approximated)",
    ),
    Feature(
        "regulations",
        Category.ACCESS,
        "Column and table <prefix>-reg-* LF-tags from the access policy component",
    ),
    Feature("domain", Category.OTHER, "Table <prefix>-domain LF-tag from the binding"),
    Feature("snapshot-retention", Category.RETENTION, "Approximated by Iceberg snapshot expiry"),
)


def hcl(value: str) -> str:
    """An HCL string literal. JSON escapes are valid HCL; interpolation is escaped."""
    return json.dumps(value).replace("${", "$${").replace("%{", "%%{")


def ident(name: str) -> str:
    cleaned = NAME.sub("_", name.lower())
    return cleaned if cleaned[:1].isalpha() else f"t_{cleaned}"


# Regulations, sensitivity, and the access policy component for one contract.
Access = tuple[list[str], str | None, Component]


@dataclass
class Column:
    name: str
    type: str
    required: bool
    sensitivity: str


@dataclass
class Table:
    resource: str
    name: str
    zone: str
    columns: list[Column] = field(default_factory=list[Column])
    sensitivity: str = ""
    regulations: list[str] = field(default_factory=list[str])
    snapshot_hours: int | None = None
    tags_owner: str | None = None  # authztools project that tags this table instead


def iceberg_type(prop: dict[str, Json]) -> str | None:
    """The Iceberg primitive type for an ODCS property, or None when it has none."""
    physical = prop.get("physicalType")
    if isinstance(physical, str) and PRIMITIVE.match(physical.strip().lower()):
        return re.sub(r"\s+", "", physical.strip().lower())
    logical = prop.get("logicalType")
    options = as_dict(prop.get("logicalTypeOptions"))
    fmt = options.get("format")
    if logical == "string":
        return "uuid" if fmt == "uuid" else "string"
    if logical == "integer":
        if fmt in ("i8", "i16", "i32", "u8", "u16"):
            return "int"
        return "decimal(38,0)" if fmt in ("i128", "u64", "u128") else "long"
    if logical == "number":
        return "float" if fmt == "f32" else "double"
    if logical == "timestamp":
        return "timestamptz" if options.get("timezone") is True else "timestamp"
    if logical in ("boolean", "date", "time"):
        return str(logical)
    return None


class AwsLakehouseTranslator:
    name: str = "aws-lakehouse"
    version: str = __version__
    interface_versions: tuple[int, ...] = (INTERFACE_VERSION,)
    binding_schema: dict[str, Json] = BINDING_SCHEMA
    features: tuple[Feature, ...] = FEATURES

    def translate(self, request: TranslationInput) -> TranslationResult:
        return _Run(request).run()


class _Run:
    def __init__(self, request: TranslationInput) -> None:
        self.request = request
        self.product = request.product
        settings = request.binding.settings
        self.zones: dict[str, str] = {
            str(k): str(v) for k, v in as_dict(settings.get("zones")).items()
        }
        self.sensitivities = [str(v) for v in as_list(settings.get("sensitivityValues"))] or list(
            CLASSIFICATIONS
        )
        mapping = as_dict(settings.get("classificationMap"))
        self.classification_map: dict[str, str] = (
            {str(k): str(v) for k, v in mapping.items()}
            if mapping
            else {c: c for c in CLASSIFICATIONS if c in self.sensitivities}
        )
        self.regulations = [str(v) for v in as_list(settings.get("regulations"))] or list(
            DEFAULT_REGULATIONS
        )
        self.domain = settings.get("domain")
        self.binding_location = request.binding.document.location("/settings")
        self.coverage: list[CoverageEntry] = []
        # Contract id -> "<authztools.yaml> (target <id>)" for tables authztools tags.
        self.tag_owners: dict[str, str] = {}

    def cover(
        self,
        feature: str,
        category: Category,
        status: Status,
        where: Location | None,
        reason: str = "",
    ) -> None:
        self.coverage.append(CoverageEntry(feature, category, status, where, reason))

    # --- inputs ------------------------------------------------------------

    def _contracts(self, component: Component) -> list[tuple[Contract, str | None]]:
        """(contract, object name or None for all) that a component applies to."""
        found: list[tuple[Contract, str | None]] = []
        for target in component.applies_to:
            ids: set[str] = set()
            if isinstance(target.get("contractId"), str):
                ids.add(str(target["contractId"]))
            if isinstance(target.get("port"), str):
                ids |= port_contract_ids(self.product, {str(target["port"])})
            for contract_id in sorted(ids):
                contract = owned_contract(self.product, contract_id)
                if contract is not None:
                    obj = target.get("object")
                    found.append((contract, obj if isinstance(obj, str) else None))
        return found

    def _access(self) -> dict[str, Access]:
        """Contract id -> (regulations, sensitivity, component) from access policy components."""
        found: dict[str, Access] = {}
        for component in components(self.product, "accessPolicy"):
            spec = component.spec
            regulations = sorted(str(r) for r in as_list(spec.get("regulations")))
            sensitivity = spec.get("sensitivity")
            for contract, _ in self._contracts(component):
                found[contract.id] = (
                    regulations,
                    str(sensitivity) if isinstance(sensitivity, str) else None,
                    component,
                )
            owner = self._tag_owner(component)
            if owner is not None:
                for contract, _ in self._contracts(component):
                    self.tag_owners[contract.id] = owner
            if as_list(spec.get("policies")) or as_list(spec.get("permittedPurposes")):
                self.cover(
                    "fine-grained policies and permitted purposes",
                    Category.OTHER,
                    Status.UNSUPPORTED,
                    component.location("/spec"),
                    "applied by authorization-sdlc-tools, not by LF-tags",
                )
        return found

    def _tag_owner(self, component: Component) -> str | None:
        """The first referenced authztools project with a Lake Formation target, if any."""
        root = self.request.model.root.resolve()
        base = self.request.model.root / self.product.directory
        for raw in as_list(component.spec.get("policies")):
            path = as_dict(raw).get("path")
            if not isinstance(path, str):
                continue
            config = (base / path).resolve()
            if not config.is_relative_to(root) or not config.is_file():
                continue  # ACC001
            try:
                target = load_project(config).lakeformation()
            except AuthzError as error:
                # Fail closed: emitting tags might fight authztools over the same tables.
                raise ValueError(f"access policy {path}: {error}") from error
            if target is not None:
                return f"{config.relative_to(root).as_posix()} (target {target.id})"
        return None

    def _sensitivity(self, classification: Json, where: Location, what: str) -> str | None:
        if not isinstance(classification, str):
            # FR-066: never broader than the most restrictive value.
            self.cover(
                f"classification of {what}",
                Category.CLASSIFICATION,
                Status.APPROXIMATED,
                where,
                f"missing; tagged {self.sensitivities[-1]}",
            )
            return self.sensitivities[-1]
        mapped = self.classification_map.get(classification)
        if mapped is None or mapped not in self.sensitivities:
            self.cover(
                f"classification {classification} on {what}",
                Category.CLASSIFICATION,
                Status.UNSUPPORTED,
                where,
                "no sensitivity value for it in the binding"
                f" (values: {', '.join(self.sensitivities)})",
            )
            return None
        self.cover(
            f"classification {classification} on {what}",
            Category.CLASSIFICATION,
            Status.TRANSLATED,
            where,
        )
        return mapped

    def _max(self, values: list[str]) -> str:
        return max(values, key=self.sensitivities.index) if values else self.sensitivities[-1]

    def _table(
        self, obj: SchemaObject, zone: str, storage: Component, access: Access | None
    ) -> Table | None:
        physical = obj.data.get("physicalName")
        name = physical if isinstance(physical, str) and physical else obj.name
        table = Table(ident(name), name, zone, tags_owner=self.tag_owners.get(obj.contract.id))
        for at, prop in obj.properties():
            name = prop.get("name")
            if not isinstance(name, str):
                continue
            where = obj.contract.document.location(at)
            column_type = iceberg_type(prop)
            if column_type is None:
                self.cover(
                    f"column {obj.name}.{name}",
                    Category.SCHEMA,
                    Status.UNSUPPORTED,
                    where,
                    f"logical type {prop.get('logicalType')!r} has no Iceberg primitive;"
                    " nested types are not supported by the provider",
                )
                continue
            self.cover(f"column {obj.name}.{name}", Category.SCHEMA, Status.TRANSLATED, where)
            if table.tags_owner is not None:
                table.columns.append(Column(name, column_type, prop.get("required") is True, ""))
                continue
            sensitivity = self._sensitivity(
                prop.get("classification"),
                obj.contract.document.location(at + "/classification"),
                f"{obj.name}.{name}",
            )
            if sensitivity is None:
                continue
            table.columns.append(
                Column(name, column_type, prop.get("required") is True, sensitivity)
            )
        if table.tags_owner is not None:
            self.cover(
                f"classification and regulation LF-tags of {obj.name}",
                Category.CLASSIFICATION,
                Status.APPROXIMATED,
                obj.location(),
                f"tagged and granted by authztools project {table.tags_owner};"
                " dpspec writes no LF-tags for this table",
            )
            if self.domain is not None:
                self.cover(
                    f"domain LF-tag of {obj.name}",
                    Category.OTHER,
                    Status.APPROXIMATED,
                    self.binding_location,
                    f"the binding's domain {self.domain!r} is not written: authztools project"
                    f" {table.tags_owner} owns this table's LF-tags; set the domain there",
                )
            self._retention(table, obj, storage)
            return table if table.columns else None
        regulations: list[str] = access[0] if access else []
        component_sensitivity = access[1] if access else None
        component = access[2] if access else None
        values = [c.sensitivity for c in table.columns]
        if component_sensitivity is not None and component is not None:
            mapped = self._sensitivity(
                component_sensitivity,
                component.location("/spec/sensitivity"),
                f"access policy {component.id}",
            )
            if mapped is not None:
                values.append(mapped)
        table.sensitivity = self._max(values)
        for regulation in regulations:
            where = component.location("/spec/regulations") if component else None
            if regulation in self.regulations:
                self.cover(
                    f"regulation {regulation} on {obj.name}",
                    Category.ACCESS,
                    Status.TRANSLATED,
                    where,
                )
                table.regulations.append(regulation)
            else:
                self.cover(
                    f"regulation {regulation} on {obj.name}",
                    Category.ACCESS,
                    Status.UNSUPPORTED,
                    where,
                    f"not in the binding's regulations ({', '.join(self.regulations)})",
                )
        self._retention(table, obj, storage)
        return table if table.columns else None

    def _retention(self, table: Table, obj: SchemaObject, storage: Component) -> None:
        retention = as_dict(storage.spec.get("retention"))
        snapshots = as_dict(retention.get("snapshots"))
        if snapshots:
            seconds = float(snapshots.get("value", 0)) * SECONDS.get(str(snapshots.get("unit")), 0)
            table.snapshot_hours = max(1, round(seconds / 3600))
            self.cover(
                f"snapshot retention of {obj.name}",
                Category.RETENTION,
                Status.APPROXIMATED,
                storage.location("/spec/retention/snapshots"),
                "expires Iceberg snapshots, not rows",
            )
        if "rows" in retention:
            self.cover(
                f"row retention of {obj.name}",
                Category.RETENTION,
                Status.UNSUPPORTED,
                storage.location("/spec/retention/rows"),
                "S3 Tables cannot expire rows by age",
            )

    def _tables(self) -> list[Table]:
        access = self._access()
        tables: list[Table] = []
        seen: set[str] = set()
        sources: dict[tuple[str, str], tuple[str, str]] = {}  # (zone, table) -> (contract, object)
        for storage in components(self.product, "storage"):
            spec = storage.spec
            if spec.get("tableFormat", "iceberg") != "iceberg":
                self.cover(
                    f"storage {storage.id}",
                    Category.STORAGE,
                    Status.UNSUPPORTED,
                    storage.location("/spec/tableFormat"),
                    "S3 Tables store Iceberg only",
                )
                continue
            for key in ("partitioning", "sortOrder"):
                if key in spec:
                    self.cover(
                        f"{key} of {storage.id}",
                        Category.STORAGE,
                        Status.UNSUPPORTED,
                        storage.location(f"/spec/{key}"),
                        "the AWS provider cannot declare it; use an engine DDL step",
                    )
            zone = str(spec.get("zone", "consumption"))
            zone = self.zones.get(zone, zone)
            for contract, only in self._contracts(storage):
                for obj in schema_objects(contract):
                    if only is not None and obj.name != only:
                        continue
                    if not obj.is_table():
                        continue
                    physical = obj.data.get("physicalName")
                    name = physical if isinstance(physical, str) and physical else obj.name
                    source = (contract.id, obj.name)
                    previous = sources.get((zone, name))
                    if previous == source:
                        continue  # the same object reached through a port and its contract
                    if previous is not None:
                        raise ValueError(
                            f"two tables named {name!r} in zone {zone!r}: object"
                            f" {previous[1]!r} of contract {previous[0]} and object"
                            f" {obj.name!r} of contract {contract.id}; S3 Tables names are"
                            " unique in a namespace, so set a distinct physicalName"
                        )
                    sources[(zone, name)] = source
                    table = self._table(obj, zone, storage, access.get(contract.id))
                    if table is None:
                        continue
                    while table.resource in seen:
                        table.resource += "_"
                    seen.add(table.resource)
                    self.cover(
                        f"table {obj.name}", Category.STORAGE, Status.TRANSLATED, obj.location()
                    )
                    self.cover(
                        f"schema evolution of {obj.name}",
                        Category.SCHEMA,
                        Status.APPROXIMATED,
                        obj.location(),
                        "schema changes after creation need an engine DDL step",
                    )
                    tables.append(table)
        if self.domain is None:
            self.cover(
                "domain",
                Category.OTHER,
                Status.APPROXIMATED,
                self.binding_location,
                "no domain in the binding; tables inherit the tenant's domain",
            )
        return tables

    # --- output ------------------------------------------------------------

    def run(self) -> TranslationResult:
        tables = self._tables()
        result = TranslationResult(coverage=self.coverage)
        result.files["versions.tf"] = VERSIONS.encode()
        result.files["variables.tf"] = VARIABLES.encode()
        result.files["tables.tf"] = "\n".join(_table_hcl(t) for t in tables).encode()
        domain = self.domain if isinstance(self.domain, str) else None
        result.files["lf_tags.tf"] = "\n".join(_tags_hcl(t, domain) for t in tables).encode()
        result.files["outputs.tf"] = _outputs_hcl(tables).encode()
        return result


VERSIONS = """terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.59.0"
    }
  }
}
"""

VARIABLES = """variable "tenant" {
  description = "One entry of the terraform-aws-lakehouse tenants output."
  type = object({
    namespaces        = map(string)
    catalog_ids       = map(string)
    table_bucket_arns = map(string)
  })
}

variable "lf_tag_vocabulary" {
  description = "The terraform-aws-lakehouse lf_tag_vocabulary output."
  type = object({
    sensitivity = object({ key = string, values = list(string) })
    regulations = map(object({ key = string, values = list(string) }))
    domain      = object({ key = string, values = list(string) })
  })
}
"""


def _table_hcl(table: Table) -> str:
    zone = hcl(table.zone)
    lines = [
        f'resource "aws_s3tables_table" "{table.resource}" {{',
        f"  name             = {hcl(table.name)}",
        f"  namespace        = var.tenant.namespaces[{zone}]",
        f"  table_bucket_arn = var.tenant.table_bucket_arns[{zone}]",
        '  format           = "ICEBERG"',
        "",
        "  metadata {",
        "    iceberg {",
        "      schema {",
    ]
    for column in table.columns:
        lines += [
            "        field {",
            f"          name     = {hcl(column.name)}",
            f"          type     = {hcl(column.type)}",
            f"          required = {'true' if column.required else 'false'}",
            "        }",
        ]
    lines += ["      }", "    }", "  }", ""]
    if table.snapshot_hours is not None:
        lines += [
            "  maintenance_configuration = {",
            "    # S3 Tables defaults; the provider needs both entries.",
            "    iceberg_compaction = {",
            '      status = "enabled"',
            "      settings = {",
            "        target_file_size_mb = 512",
            "      }",
            "    }",
            "    iceberg_snapshot_management = {",
            '      status = "enabled"',
            "      settings = {",
            f"        max_snapshot_age_hours = {table.snapshot_hours}",
            "        min_snapshots_to_keep  = 1",
            "      }",
            "    }",
            "  }",
            "",
        ]
    lines += [
        "  # The provider replaces a table on any metadata change, which drops its data.",
        "  lifecycle {",
        "    prevent_destroy = true",
        "    ignore_changes  = [metadata]",
        "  }",
        "}",
        "",
    ]
    return "\n".join(lines)


def _list(values: list[str]) -> str:
    return "[" + ", ".join(hcl(v) for v in values) + "]"


def _target(table: Table, columns: list[str] | None) -> list[str]:
    zone = hcl(table.zone)
    block = "table_with_columns" if columns is not None else "table"
    lines = [
        f"  {block} {{",
        f"    catalog_id    = var.tenant.catalog_ids[{zone}]",
        f"    database_name = var.tenant.namespaces[{zone}]",
        f"    name          = aws_s3tables_table.{table.resource}.name",
    ]
    if columns is not None:
        lines.append(f"    column_names  = {_list(columns)}")
    return [*lines, "  }"]


def _tags_hcl(table: Table, domain: str | None) -> str:
    if table.tags_owner is not None:
        return (
            f"# {table.name}: LF-Tags, tag assignments, and grants come from authztools project\n"
            f"# {table.tags_owner}.\n"
        )
    out: list[str] = []
    by_value: dict[str, list[str]] = {}
    for column in table.columns:
        by_value.setdefault(column.sensitivity, []).append(column.name)
    column_resources: list[str] = []
    for value in sorted(by_value):
        resource = f"{table.resource}_columns_{ident(value)}"
        column_resources.append(f"aws_lakeformation_resource_lf_tag.{resource}")
        out += [
            f'resource "aws_lakeformation_resource_lf_tag" "{resource}" {{',
            *_target(table, sorted(by_value[value])),
            "",
            "  lf_tag {",
            "    key   = var.lf_tag_vocabulary.sensitivity.key",
            f"    value = {hcl(value)}",
            "  }",
            "}",
            "",
        ]
    columns = sorted(c.name for c in table.columns)
    regulations = _list(table.regulations)
    out += [
        f'resource "aws_lakeformation_resource_lf_tag" "{table.resource}_columns_regulations" {{',
        "  for_each = var.lf_tag_vocabulary.regulations",
        "",
        *_target(table, columns),
        "",
        "  lf_tag {",
        "    key   = each.value.key",
        f'    value = contains({regulations}, each.key) ? "yes" : "no"',
        "  }",
        "}",
        "",
        "# The table carries the most restrictive column values (module labeling contract).",
        f'resource "aws_lakeformation_resource_lf_tag" "{table.resource}_sensitivity" {{',
        *_target(table, None),
        "",
        "  lf_tag {",
        "    key   = var.lf_tag_vocabulary.sensitivity.key",
        f"    value = {hcl(table.sensitivity)}",
        "  }",
        "",
        f"  depends_on = [{', '.join(column_resources)}]",
        "}",
        "",
        f'resource "aws_lakeformation_resource_lf_tag" "{table.resource}_regulations" {{',
        "  for_each = var.lf_tag_vocabulary.regulations",
        "",
        *_target(table, None),
        "",
        "  lf_tag {",
        "    key   = each.value.key",
        f'    value = contains({regulations}, each.key) ? "yes" : "no"',
        "  }",
        "",
        f"  depends_on = [aws_lakeformation_resource_lf_tag.{table.resource}_columns_regulations]",
        "}",
        "",
    ]
    if domain is not None:
        out += [
            f'resource "aws_lakeformation_resource_lf_tag" "{table.resource}_domain" {{',
            *_target(table, None),
            "",
            "  lf_tag {",
            "    key   = var.lf_tag_vocabulary.domain.key",
            f"    value = {hcl(domain)}",
            "  }",
            "}",
            "",
        ]
    return "\n".join(out)


def _outputs_hcl(tables: list[Table]) -> str:
    lines = ['output "table_arns" {', '  description = "<zone>/<table> -> ARN."', "  value = {"]
    lines += [
        f"    {hcl(t.zone + '/' + t.name)} = aws_s3tables_table.{t.resource}.arn" for t in tables
    ]
    lines += ["  }", "}", ""]
    return "\n".join(lines)


__all__ = ["AwsLakehouseTranslator", "iceberg_type"]
