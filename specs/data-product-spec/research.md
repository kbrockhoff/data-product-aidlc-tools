# Research: Data Product Specification and Translation

**Plan**: [plan.md](plan.md) | **Date**: 2026-12-09

Results of the Phase 0 research items. Versions were checked on 2026-12-09.

## R1: `datacontract-cli` for tests

**Decision**: hybrid. Wrap `datacontract-cli` behind an internal runner
interface for fixture and live tests. Keep lint native, and keep rule IDs,
`text` and non-native `custom` rule handling, and reporting in `dpspec`.

| Finding | Detail |
| --- | --- |
| Version | 1.2.12, released 2026-12-03. ODCS 3.2.0 supported since 1.2.0 (2026-09-08) |
| Library use | `DataContract(data_contract=..., server=..., duckdb_connection=..., quality_ids=...).test()` returns a `Run` with `checks[]`. Each check has `result` (passed, failed, warning, error, skipped), `reason`, and `qualityId`, which is the ODCS `quality.id` |
| Local fixtures | CSV and Parquet through DuckDB (`type: local`) |
| Athena | Through `ibis[athena]`, with ambient or session credentials. Needs `athena:StartQueryExecution` and write access to a query result location |
| Library metrics | `rowCount`, `duplicateValues`, `nullValues`, `missingValues`, `invalidValues`, with `unit: percent` |
| `sql` rules | Run in the server dialect. Write statements are refused |
| `text` rules | No check is produced |
| `custom` rules | Only `engine: datacontract-cli` runs. Other engines produce no check |
| License and footprint | MIT. Python 3.10 to 3.14. About 22 core dependencies, plus `[duckdb]`, `[parquet]`, `[csv]`, and `[athena]` extras |

Consequences for the plan:

- The adapter maps checks to findings by `qualityId`, and reports quality rules
  without an `id`, `text` rules, and non-native `custom` rules as `not run`.
- Open issue datacontract-cli#1876: two schema-level rules of the same metric
  share a check key, which gives false results. The adapter detects duplicate
  keys and reports those rules as `not run`, until the issue is fixed.
  Verified in the Phase 5 spike with 1.2.12: the collision breaks every check
  on that schema object ("Duplicate column name ... in result set"), not just
  the two rules. The adapter therefore removes colliding rules from the
  contract before running it (`TST006`).
- Open issue datacontract-cli#1485: SQL rules have no percentage thresholds.
  Contracts must express SQL thresholds in the query result.
- Pin `datacontract-cli[duckdb,athena]~=1.2.12`. It releases about weekly, and
  unknown-field warnings become errors in its next major version.
- Live tests are read-only for data, but Athena writes query results. The
  binding names a dedicated result location, and the live-test role may write
  only there. Spec FR-053 is met because no product data is changed.

Verified in Phase 5: an end-to-end run on the Customer 360 fixtures, with
the contract passed as a string and a `local` server added in memory, so the
committed contract keeps no `servers`.

## R2: Official schema files

**Decision**: vendor these files unmodified, pinned to commits, with SHA-256
checksums, in `packages/dpspec/src/dpspec/schemas/official/`.
`tools/vendor_schemas.py` verifies them offline, and `--update` downloads and
checks them.

| Standard | Source file | Commit | JSON Schema draft |
| --- | --- | --- | --- |
| ODPI ODPS 4.2 | `Open-Data-Product-Initiative/v4.2` `source/schema/odps.json` | `8f2b4b5`, "Release ODPS 4.2". The repository has no tags | 2020-12 |
| Bitol ODPS 1.1.0 | `bitol-io/open-data-product-standard` `schema/odps-json-schema-v1.1.0.json` | `0499503`, tag `v1.1.0` | 2019-09 |
| ODCS 3.2.0 | `bitol-io/open-data-contract-standard` `schema/odcs-json-schema-v3.2.0.json` | `f0bdad9`, tag `v3.2.0` | 2019-09 |

- No schema has external `$ref`s, so each file is self-contained.
- ODPI also publishes `odps.yaml`, which is identical in content to `odps.json`.
- All three are Apache-2.0. `sources.json` records the license.
- All 24 files under `examples/` validate against the vendored schemas with no
  errors.
- The plan named Draft 7. It is corrected to Draft 2019-09 for the Bitol
  standards.

## R3: AWS provider support for S3 Tables

The `terraform-aws-lakehouse` module requires `hashicorp/aws >= 6.59.0`.

| Feature | Supported | Resource or attribute | Caveat |
| --- | --- | --- | --- |
| Iceberg schema at creation | Yes | `aws_s3tables_table.metadata.iceberg.schema.field` (`name`, `type`, `required`) | Field IDs are not exposed. The schema is not read back, so engine changes are not drift |
| Primitive types | Yes | `field.type` | boolean, int, long, float, double, `decimal(p,s)`, date, time, timestamp, timestamptz, string, uuid, `fixed(n)`, binary |
| Nested struct, list, map | No | None | The AWS API supports them, the provider does not |
| Partition spec, sort order | No | Only `metadata.iceberg.properties` | Needs an engine DDL step |
| Schema change | Replace | Every `metadata` attribute forces replacement | A change destroys the table and its data |
| Table and column LF-tags | Yes | `aws_lakeformation_resource_lf_tag` (singular) with `table` or `table_with_columns` | `catalog_id = "<account>:s3tablescatalog/<bucket>"`, `database_name = <tenant>`. The module uses the same pattern |
| Snapshot retention | Yes | `maintenance_configuration.iceberg_snapshot_management` | Expires snapshots, not rows. Not row-level retention |
| Compaction | Partly | `maintenance_configuration.iceberg_compaction` | Target file size only, not strategy |
| Namespace | Created by the module | `aws_s3tables_namespace` in `modules/tenant` | The translator must not create it |

Consequences for the plan:

- Use the singular `aws_lakeformation_resource_lf_tag`. The plural
  `aws_lakeformation_resource_lf_tags` plans a replacement on every apply and,
  on delete, removes tags other owners set.
- Generated tables get `lifecycle { prevent_destroy = true }` and
  `ignore_changes = [metadata]`, so a column change never drops data. Schema
  evolution after creation is reported as `approximated`, with an engine DDL
  step left to the pipeline.
- Nested types (`object`, `array`, `map`), partitioning, and sort order are
  `unsupported` in this target for now. They are not access, classification, or
  retention features, so they are reported without failing the run.
- Retention maps to snapshot expiration as `approximated`. Row-level retention
  is `unsupported`, and the run fails (spec FR-065).
- Leave `encryption_configuration` unset so tables inherit the bucket key.
- Deployment needs the Terraform principal on the module's
  `governance_config.direct_access_exempt_principal_arns`, because the bucket
  policy denies `s3tables:CreateTable` to everyone else, and ASSOCIATE rights on
  the LF-tags. `docs/adopting.md` must say so.
- New tables inherit the tenant's most restrictive labels until tagged. The
  translator tags every column, then sets the table tag to the most
  restrictive column value, as the module README's labeling contract requires.

## R4: `authorization-sdlc-tools` interface

**Status**: deferred. `authorization-sdlc-tools` has not been implemented yet
(confirmed 2026-12-09).

Until it exists:

- `ACC` rules check only that each referenced policy path exists in the
  product repository (FR-024, first half).
- Lint reports `ACC100`, "policies not validated", as a warning for each
  product with policy references (FR-025).
- The role match in FR-024 is deferred, because no policy format exists yet.
- The access policy component treats policy files as opaque. Nothing in
  `dpspec` parses them, so their format can be chosen freely later.

When `authorization-sdlc-tools` is built, this item resumes: how policy files
are named, how they state covered roles, and how the CLI reports validation
results in a machine-readable form.

## R5: dbt version and type mapping

**Decision**: pin `dbt-core~=1.12.8` and `dbt-duckdb~=1.11.1`, and add
`dbt-athena~=1.11.3` when the Athena target is used. Exclude dbt 2.x (Fusion),
which is pre-release on PyPI and is not known to support DuckDB or Athena.

Generated YAML follows dbt 1.12 rules, which raise deprecation warnings
otherwise:

- `contract`, `access`, `group`, `meta`, and `tags` go under `config:`. Custom
  keys go only inside `meta`.
- Every column in an enforced contract has `name` and `data_type`.
- Tests use `data_tests:`, and generic test arguments go under `arguments:`.
- A primary key over several columns is a model-level constraint.
  Constraints apply only to `table` and `incremental` models.
- DuckDB enforces all constraint types. Athena enforces none, so the
  translator always emits `data_tests` alongside constraints.

Type mapping. When `physicalType` is present it wins, because enforced
contracts compare against the warehouse type. ODCS 3.2.0 has no precision or
scale option, so decimals require `physicalType`.

| ODCS `logicalType` and options | DuckDB | Athena |
| --- | --- | --- |
| `string` | `varchar` | `varchar` |
| `date` | `date` | `date` |
| `timestamp` | `timestamp` | `timestamp(6)` |
| `timestamp`, `timezone: true` | `timestamptz` | `timestamp(6) with time zone` |
| `time` | `time` | `varchar` (Athena has no Iceberg time) |
| `integer`, format `i8`/`i16`/`i32`/`i64` (default)/`i128` | `tinyint`/`smallint`/`integer`/`bigint`/`hugeint` | `integer` up to `i32`, else `bigint`; `i128` is `decimal(38,0)` |
| `number`, format `f32`/`f64` (default) | `float`/`double` | `real`/`double` |
| `boolean` | `boolean` | `boolean` |
| `object` | `struct(...)` | `row(...)` |
| `array` | `T[]` | `array(T)` |
| `map` | `map(K,V)` | `map(K,V)` |
| `vector` | `float[n]` | `array(real)` |

The Athena column is not yet checked against dbt-athena's contract type
comparison.

ODCS library quality metrics to dbt tests:

| Metric | dbt test | Package |
| --- | --- | --- |
| `nullValues`, `mustBe: 0` | `not_null`, plus a `not_null` constraint | Built in |
| `nullValues`, row threshold | `not_null` with `config.error_if` | Built in |
| `missingValues` | Project generic test | None |
| `invalidValues` with `validValues` | `accepted_values` | Built in |
| `invalidValues` with `pattern` | Project generic regex test (`regexp_full_match` on DuckDB, `regexp_like` on Athena) | None |
| `duplicateValues`, one column | `unique` | Built in |
| `duplicateValues`, several columns | `dbt_utils.unique_combination_of_columns` | dbt-utils 1.4.2 |
| `rowCount` | Project generic test | None |
| Any metric with `unit: percent` | Project generic test `odcs_metric_percent` | None |

`error_if` and `warn_if` count failing rows, so percentage thresholds need the
project generic test. The translator writes its own small set of generic tests
into the generated project instead of depending on dbt-expectations.
