"""dpspec translator for dbt (spec FR-069, plan "dbt translator", research R5).

It writes a dbt 1.12 project fragment that a dbt project adds to its
``model-paths``, ``test-paths``, and ``macro-paths``:

- ``models/_dpspec_sources.yml``: a source per input port with a contract;
- ``models/_dpspec_models.yml``: properties for every schema object a
  transformation component writes, with an enforced contract, column data
  types, constraints, classification meta, and ``data_tests``;
- ``macros/dpspec_odcs_metric.sql``: one generic test for ODCS library metrics
  that the built-in tests cannot express (thresholds, percentages, patterns,
  several columns, row counts);
- ``tests/<model>__<rule>.sql``: a singular test per ODCS ``sql`` rule.

The model SQL stays in the dbt project. Classification is recorded as meta
and tags; data access is enforced by the warehouse, not by dbt.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any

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
    SchemaObject,
    as_dict,
    as_list,
    components,
    most_restrictive,
    owned_contract,
    schema_objects,
)
from ruamel.yaml import YAML

Json = Any

try:
    __version__ = version("dpspec-dbt")
except PackageNotFoundError:  # pragma: no cover - running from a source tree
    __version__ = "0.0.0"

ADAPTERS = ("duckdb", "athena")

BINDING_SCHEMA: dict[str, Json] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["adapter"],
    "properties": {
        "project": {"description": "dbt project name.", "type": "string"},
        "adapter": {"enum": list(ADAPTERS)},
        "schema": {"description": "Schema the models are built in.", "type": "string"},
        "sources": {
            "description": "Input port name -> schema that holds its tables.",
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
    },
}

FEATURES = (
    Feature("sources", Category.SCHEMA, "dbt sources from input ports with contracts"),
    Feature("model contract", Category.SCHEMA, "Enforced model contracts with column data types"),
    Feature("constraints", Category.SCHEMA, "not_null and primary_key constraints"),
    Feature("quality", Category.QUALITY, "data_tests from ODCS library and sql rules"),
    Feature("classification", Category.CLASSIFICATION, "Column and model meta and tags"),
    Feature("access", Category.ACCESS, "Model access level from the access policy component"),
)

OPERATORS = {
    "mustBe": "=",
    "mustNotBe": "<>",
    "mustBeGreaterThan": ">",
    "mustBeGreaterOrEqualTo": ">=",
    "mustBeLessThan": "<",
    "mustBeLessOrEqualTo": "<=",
}
INTEGER_TYPES = {
    "duckdb": {
        "i8": "tinyint",
        "i16": "smallint",
        "i32": "integer",
        "i64": "bigint",
        "i128": "hugeint",
    },
    "athena": {
        "i8": "integer",
        "i16": "integer",
        "i32": "integer",
        "i64": "bigint",
        "i128": "decimal(38,0)",
    },
}
SCALAR_TYPES = {
    "duckdb": {
        "string": "varchar",
        "date": "date",
        "timestamp": "timestamp",
        "timestamptz": "timestamptz",
        "time": "time",
        "boolean": "boolean",
        "f32": "float",
        "f64": "double",
    },
    "athena": {
        "string": "varchar",
        "date": "date",
        "timestamp": "timestamp(6)",
        "timestamptz": "timestamp(6) with time zone",
        "time": "varchar",
        "boolean": "boolean",
        "f32": "real",
        "f64": "double",
    },
}
IDENT = re.compile(r"[^a-z0-9_]")

METRIC_MACRO = """{#- Generic test for ODCS library quality metrics (dpspec).
    value_sql is an aggregate that counts failing rows, or the metric itself.
    The test fails when the value, as a row count or a percentage of rows,
    does not satisfy pass_condition. -#}
{% test dpspec_odcs_metric(model, value_sql, pass_condition, percent=false, column_name=none) %}
with metric as (
    select {{ value_sql }} as metric_value, count(*) as row_count
    from {{ model }}
)
select metric_value, row_count
from metric
where not (
    {% if percent %}100.0 * metric_value / nullif(row_count, 0){% else %}metric_value{% endif %}
    {{ pass_condition }}
)
{% endtest %}
"""


def ident(name: str) -> str:
    cleaned = IDENT.sub("_", name.lower())
    return cleaned if cleaned[:1].isalpha() else f"m_{cleaned}"


def literal(value: Json) -> str:
    """A SQL literal for an ODCS value."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def data_type(prop: dict[str, Json], adapter: str) -> str | None:
    """The warehouse type for an ODCS property, per research R5; None for nested types."""
    physical = prop.get("physicalType")
    if isinstance(physical, str) and physical.strip():
        return physical.strip()
    logical = prop.get("logicalType")
    options = as_dict(prop.get("logicalTypeOptions"))
    fmt = options.get("format")
    scalars = SCALAR_TYPES[adapter]
    if logical == "integer":
        return INTEGER_TYPES[adapter].get(str(fmt), INTEGER_TYPES[adapter]["i64"])
    if logical == "number":
        return scalars["f32"] if fmt == "f32" else scalars["f64"]
    if logical == "timestamp":
        return scalars["timestamptz" if options.get("timezone") is True else "timestamp"]
    if isinstance(logical, str) and logical in scalars:
        return scalars[logical]
    return None


def pass_condition(rule: dict[str, Json]) -> str | None:
    """The SQL condition a passing metric value satisfies, or None."""
    for key, operator in OPERATORS.items():
        if key in rule:
            return f"{operator} {literal(rule[key])}"
    for key, negate in (("mustBeBetween", ""), ("mustNotBeBetween", "not ")):
        bounds = as_list(rule.get(key))
        if len(bounds) == 2:
            return f"{negate}between {literal(bounds[0])} and {literal(bounds[1])}"
    return None


@dataclass
class Model:
    name: str
    obj: SchemaObject
    properties: dict[str, Json] = field(default_factory=dict[str, Json])


class DbtTranslator:
    name: str = "dbt"
    version: str = __version__
    interface_versions: tuple[int, ...] = (INTERFACE_VERSION,)
    binding_schema: dict[str, Json] = BINDING_SCHEMA
    features: tuple[Feature, ...] = FEATURES

    def translate(self, request: TranslationInput) -> TranslationResult:
        return _Run(request).run()


class _Run:
    def __init__(self, request: TranslationInput) -> None:
        self.product = request.product
        settings = request.binding.settings
        self.adapter = str(settings.get("adapter"))
        self.sources_schema = {str(k): str(v) for k, v in as_dict(settings.get("sources")).items()}
        self.coverage: list[CoverageEntry] = []
        self.singular: dict[str, str] = {}
        self.uses_metric = False

    def cover(
        self,
        feature: str,
        category: Category,
        status: Status,
        where: Location | None,
        reason: str = "",
    ) -> None:
        self.coverage.append(CoverageEntry(feature, category, status, where, reason))

    # --- sources -----------------------------------------------------------

    def _sources(self) -> list[dict[str, Json]]:
        sources: list[dict[str, Json]] = []
        bitol = self.product.files.bitol
        for port in self.product.ports:
            if port.kind != "input":
                continue
            where = bitol.location(port.pointer) if bitol else None
            if port.contract is None:
                self.cover(
                    f"source {port.name}",
                    Category.SCHEMA,
                    Status.UNSUPPORTED,
                    where,
                    "the input port has no contract; declare its tables in the dbt project",
                )
                continue
            name = ident(port.name)
            tables: list[dict[str, Json]] = []
            for obj in schema_objects(port.contract):
                columns = [
                    {k: v for k, v in column.items() if k in ("name", "description", "data_type")}
                    for column in self._columns(obj, with_tests=False)
                ]
                table: dict[str, Json] = {"name": obj.name}
                if isinstance(obj.data.get("description"), str):
                    table["description"] = obj.data["description"]
                table["columns"] = columns
                tables.append(table)
            sources.append(
                {
                    "name": name,
                    "description": f"Input port {port.name}: contract {port.contract.name}"
                    f" {port.contract.version}",
                    "schema": self.sources_schema.get(port.name, name),
                    "config": {
                        "meta": {
                            "dpspec": {
                                "contractId": port.contract.id,
                                "contractVersion": port.contract.version,
                            }
                        }
                    },
                    "tables": tables,
                }
            )
            self.cover(f"source {port.name}", Category.SCHEMA, Status.TRANSLATED, where)
        return sources

    # --- models ------------------------------------------------------------

    def _outputs(self) -> list[tuple[Contract, str]]:
        found: list[tuple[Contract, str]] = []
        for component in components(self.product, "transformation"):
            for target in as_list(component.spec.get("outputs")):
                entry = as_dict(target)
                contract_id, obj = entry.get("contractId"), entry.get("object")
                if not isinstance(contract_id, str):
                    continue
                contract = owned_contract(self.product, contract_id)
                if contract is None:
                    continue
                names = (
                    [obj] if isinstance(obj, str) else [o.name for o in schema_objects(contract)]
                )
                found += [(contract, n) for n in names if (contract, n) not in found]
            code = as_dict(component.spec.get("code")).get("path")
            self.cover(
                f"transformation {component.id}",
                Category.TRANSFORMATION,
                Status.APPROXIMATED,
                component.location("/spec"),
                f"model SQL stays in the dbt project (see {code})"
                if code
                else "model SQL stays in the dbt project",
            )
        return found

    def _access(self) -> dict[str, tuple[str, Location]]:
        """Contract id -> (dbt access level, location) from access policy components."""
        found: dict[str, tuple[str, Location]] = {}
        for component in components(self.product, "accessPolicy"):
            level = "public" if component.spec.get("sensitivity") == "public" else "protected"
            for target in component.applies_to:
                ids: set[str] = set()
                if isinstance(target.get("contractId"), str):
                    ids.add(str(target["contractId"]))
                if isinstance(target.get("port"), str):
                    ids |= {
                        p.contract_id
                        for p in self.product.ports
                        if p.name == target["port"] and p.contract_id
                    }
                for contract_id in ids:
                    found[contract_id] = (level, component.location("/spec/sensitivity"))
            if as_list(component.spec.get("policies")) or as_list(
                component.spec.get("permittedPurposes")
            ):
                self.cover(
                    "fine-grained policies and permitted purposes",
                    Category.OTHER,
                    Status.UNSUPPORTED,
                    component.location("/spec"),
                    "applied by authorization-sdlc-tools, not by dbt",
                )
        return found

    def _columns(self, obj: SchemaObject, *, with_tests: bool) -> list[dict[str, Json]]:
        columns: list[dict[str, Json]] = []
        keys = [p for _, p in obj.properties() if p.get("primaryKey") is True]
        for at, prop in obj.properties():
            name = prop.get("name")
            if not isinstance(name, str):
                continue
            column: dict[str, Json] = {"name": name}
            if isinstance(prop.get("description"), str):
                column["description"] = prop["description"]
            column_type = data_type(prop, self.adapter)
            if column_type is not None:
                column["data_type"] = column_type
            elif with_tests:
                self.cover(
                    f"column {obj.name}.{name}",
                    Category.SCHEMA,
                    Status.UNSUPPORTED,
                    obj.location(at),
                    f"no {self.adapter} type for logical type"
                    f" {prop.get('logicalType')!r}; the model contract is not enforced",
                )
            if not with_tests:
                columns.append(column)
                continue
            constraints: list[dict[str, Json]] = []
            tests: list[Json] = []
            if prop.get("required") is True or prop.get("primaryKey") is True:
                constraints.append({"type": "not_null"})
                tests.append("not_null")
            if prop.get("primaryKey") is True and len(keys) == 1:
                constraints.append({"type": "primary_key"})
                tests.append("unique")
            elif prop.get("unique") is True:
                tests.append("unique")
            values = [as_dict(v).get("value") for v in as_list(prop.get("enum"))]
            if values:
                tests.append({"accepted_values": {"arguments": {"values": values}}})
            tests += self._quality(obj, name, at, prop)
            classification = prop.get("classification")
            if not isinstance(classification, str):
                classification = most_restrictive([])  # FR-066
            column["config"] = {
                "meta": {"classification": classification},
                "tags": [f"classification:{classification}"],
            }
            if constraints:
                column["constraints"] = constraints
            unique_tests: list[Json] = []
            for test in tests:
                if test not in unique_tests:
                    unique_tests.append(test)
            if unique_tests:
                column["data_tests"] = unique_tests
            columns.append(column)
        return columns

    def _quality(
        self, obj: SchemaObject, column: str | None, at: str, node: dict[str, Json]
    ) -> list[Json]:
        """data_tests for the quality rules on a property (column) or object (None)."""
        tests: list[Json] = []
        for index, raw in enumerate(as_list(node.get("quality"))):
            rule = as_dict(raw)
            where = obj.location(f"{at}/quality/{index}")
            rule_id = str(rule.get("id") or f"rule_{index}")
            label = f"quality {rule_id} on {obj.name}" + (f".{column}" if column else "")
            kind = rule.get("type", "library")
            if kind == "text":
                self.cover(
                    label,
                    Category.QUALITY,
                    Status.APPROXIMATED,
                    where,
                    "text rules are for people; kept in the model description",
                )
                continue
            if kind == "sql":
                test = self._sql_test(obj, column, rule, rule_id)
                status = Status.TRANSLATED if test else Status.UNSUPPORTED
                self.cover(
                    label,
                    Category.QUALITY,
                    status,
                    where,
                    "" if test else "sql rule without a query or comparison",
                )
                continue
            if kind != "library":
                self.cover(
                    label,
                    Category.QUALITY,
                    Status.UNSUPPORTED,
                    where,
                    f"{kind} rules are not translated",
                )
                continue
            test = self._library_test(obj, column, rule, rule_id)
            if test is None:
                self.cover(
                    label,
                    Category.QUALITY,
                    Status.UNSUPPORTED,
                    where,
                    f"metric {rule.get('metric')!r} with these arguments has no dbt test",
                )
                continue
            self.cover(label, Category.QUALITY, Status.TRANSLATED, where)
            tests.append(test)
        return tests

    def _library_test(
        self, obj: SchemaObject, column: str | None, rule: dict[str, Json], rule_id: str
    ) -> Json | None:
        metric = rule.get("metric")
        arguments = as_dict(rule.get("arguments"))
        condition = pass_condition(rule)
        percent = rule.get("unit") == "percent"
        if condition is None:
            return None
        zero_rows = condition == "= 0" and not percent
        valid = as_list(arguments.get("validValues"))
        if column is not None and zero_rows:
            if metric == "nullValues":
                return "not_null"
            if metric == "duplicateValues":
                return "unique"
            if metric == "invalidValues" and valid and "pattern" not in arguments:
                return {"accepted_values": {"arguments": {"values": valid}}}
        value_sql = self._value_sql(column, metric, arguments)
        if value_sql is None:
            return None
        self.uses_metric = True
        test: dict[str, Json] = {
            "name": f"{ident(obj.name)}__{ident(rule_id)}",
            "arguments": {
                "value_sql": value_sql,
                "pass_condition": condition,
                "percent": percent,
            },
        }
        if rule.get("severity") in ("warning", "info"):
            test["config"] = {"severity": "warn"}
        return {"dpspec_odcs_metric": test}

    def _failing(self, condition: str) -> str:
        return f"sum(case when {condition} then 1 else 0 end)"

    def _value_sql(
        self, column: str | None, metric: Json, arguments: dict[str, Json]
    ) -> str | None:
        if metric == "rowCount":
            return "count(*)"
        if metric == "duplicateValues":
            names = [str(p) for p in as_list(arguments.get("properties"))] or (
                [column] if column else []
            )
            if not names:
                return None
            key = names[0] if len(names) == 1 else "(" + ", ".join(names) + ")"
            return f"count(*) - count(distinct {key})"
        if column is None:
            return None
        if metric == "nullValues":
            return self._failing(f"{column} is null")
        if metric == "missingValues":
            missing = [v for v in as_list(arguments.get("missingValues")) if v is not None]
            values = ", ".join(literal(v) for v in missing)
            extra = f" or {column} in ({values})" if values else ""
            return self._failing(f"{column} is null{extra}")
        if metric == "invalidValues":
            valid = as_list(arguments.get("validValues"))
            pattern = arguments.get("pattern")
            if valid:
                values = ", ".join(literal(v) for v in valid)
                return self._failing(f"{column} is not null and {column} not in ({values})")
            if isinstance(pattern, str):
                if self.adapter == "duckdb":
                    match = f"regexp_full_match({column}, {literal(pattern)})"
                else:
                    match = f"regexp_like({column}, {literal('^(?:' + pattern + ')$')})"
                return self._failing(f"{column} is not null and not {match}")
        return None

    def _sql_test(
        self, obj: SchemaObject, column: str | None, rule: dict[str, Json], rule_id: str
    ) -> bool:
        query, condition = rule.get("query"), pass_condition(rule)
        if not isinstance(query, str) or condition is None:
            return False
        body = query.strip().rstrip(";")
        body = body.replace("{object}", "{{ ref(" + literal(obj.name) + ") }}")
        if column is not None:
            body = body.replace("{property}", column)
        percent = rule.get("unit") == "percent"
        note = "-- The query returns a percentage.\n" if percent else ""
        indented = "\n".join("    " + line for line in body.splitlines())
        sql = (
            f"-- ODCS sql rule {rule_id} on {obj.name}"
            + (f".{column}" if column else "")
            + "\n"
            + note
            + "select value\nfrom (\n"
            + indented
            + f"\n) as dpspec_check (value)\nwhere not (value {condition})\n"
        )
        if rule.get("severity") in ("warning", "info"):
            sql = "{{ config(severity='warn') }}\n" + sql
        self.singular[f"tests/{ident(obj.name)}__{ident(rule_id)}.sql"] = sql
        return True

    def _model(
        self, contract: Contract, obj: SchemaObject, access: tuple[str, Location] | None
    ) -> dict[str, Json]:
        columns = self._columns(obj, with_tests=True)
        enforced = all("data_type" in c for c in columns)
        classifications = [str(c["config"]["meta"]["classification"]) for c in columns]
        level, access_location = access or ("protected", None)
        texts = [
            str(as_dict(r).get("description"))
            for r in as_list(obj.data.get("quality"))
            if as_dict(r).get("type") == "text" and as_dict(r).get("description")
        ]
        description = str(obj.data.get("description") or "")
        if texts:
            items = "\n".join(f"- {t}" for t in texts)
            description = f"{description}\n\nQuality:\n{items}"
        model: dict[str, Json] = {"name": obj.name}
        if description:
            model["description"] = description.strip()
        model["config"] = {
            "materialized": "table",
            "contract": {"enforced": enforced},
            "access": level,
            "meta": {
                "dpspec": {
                    "contractId": contract.id,
                    "contractVersion": contract.version,
                    "classification": most_restrictive(classifications),
                }
            },
            "tags": ["dpspec"],
        }
        keys = [str(p.get("name")) for _, p in obj.properties() if p.get("primaryKey") is True]
        if len(keys) > 1:
            model["constraints"] = [{"type": "primary_key", "columns": keys}]
        model_tests = self._quality(obj, None, obj.pointer, obj.data)
        if model_tests:
            model["data_tests"] = model_tests
        model["columns"] = columns
        self.cover(
            f"model {obj.name}",
            Category.SCHEMA,
            Status.TRANSLATED if enforced else Status.APPROXIMATED,
            obj.location(),
            "" if enforced else "contract not enforced",
        )
        self.cover(
            f"classification of {obj.name}",
            Category.CLASSIFICATION,
            Status.APPROXIMATED,
            obj.location(),
            "recorded as meta and tags; the warehouse enforces access",
        )
        self.cover(
            f"access to {obj.name}",
            Category.ACCESS,
            Status.APPROXIMATED,
            access_location or obj.location(),
            f"dbt access {level} limits ref() use, not data access",
        )
        return model

    # --- output ------------------------------------------------------------

    def run(self) -> TranslationResult:
        access = self._access()
        sources = self._sources()
        models: list[dict[str, Json]] = []
        for contract, name in self._outputs():
            obj = next((o for o in schema_objects(contract) if o.name == name), None)
            if obj is not None:
                models.append(self._model(contract, obj, access.get(contract.id)))
        result = TranslationResult(coverage=self.coverage)
        if sources:
            result.files["models/_dpspec_sources.yml"] = _yaml({"version": 2, "sources": sources})
        if models:
            result.files["models/_dpspec_models.yml"] = _yaml({"version": 2, "models": models})
        if self.uses_metric:
            result.files["macros/dpspec_odcs_metric.sql"] = METRIC_MACRO.encode()
        for path, sql in sorted(self.singular.items()):
            result.files[path] = sql.encode()
        return result


def _yaml(data: Json) -> bytes:
    yaml: Any = YAML(typ="rt", pure=True)
    yaml.default_flow_style = False
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    stream = io.StringIO()
    yaml.dump(data, stream)
    return stream.getvalue().encode("utf-8")


__all__ = ["DbtTranslator", "data_type", "literal", "pass_condition"]
