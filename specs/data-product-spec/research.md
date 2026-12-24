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

**Status**: decided (2026-12-24): D1 to D3 as proposed, and option (a) for D4. The
tooling was released as `authz-aidlc-tools` 0.1.1 (CLI `authztools`,
repository `authorization-aidlc-tools`). Findings come from its README,
`docs/guide/policy-repository.md`, `docs/design/audit-report.schema.json`
and `src/authztools/cli.py` at v0.1.1.

### What `authztools` is

- The source language is Cedar. A policy is not one file but a project
  described by an `authztools.yaml`: a Cedar schema (`*.cedarschema`),
  policies (`*.cedar`, optionally Dogwood `*.dw`), an entity snapshot
  (`entities.json`) that lists principals and resources with their
  attributes, invariants (`invariants.yaml` plus envelope policies) and
  one config per enforcement target (`lakeformation`, `agentcore`,
  `google`, `keto`). Paths in `authztools.yaml` are free and relative to
  it.
- Every rule carries an `@id`, and every finding points back to one.
- The CLI needs the pinned external toolchain (`cedar` 4.15.0, `cvc5`
  1.3.1, `dogwood` 1.2.1), found through `$CEDAR`, `.tools/bin` or
  `PATH`. Every command refuses to run on a version mismatch (exit 3).
  Everything runs offline, so FR-021 still holds.

### How policy files are named

There is no file-name convention. The unit is the `authztools.yaml`,
which names every other file. `authztools config --config <file>` checks
it without the toolchain and prints the resolved paths and targets as
JSON (exit 0), or refuses it (exit 2).

### How a policy states the roles it covers

It does not declare them. Principals are entities in `entities.json` of
the type a target names as `principal_type` (for example `User`). For
Lake Formation, the principal id maps one to one to an IAM role through
`role_arn: "arn:aws:iam::…:role/{id}"`; two principals may not share a
role. Source actions (for example `read`, `write`) map to LF permissions
through the target's `permissions` table.

What a principal may actually do is computed, not declared:
`authztools report` writes `effective_access` in `report.json`, the
principal × resource × action table over the snapshot, with the
determining rules (`by`) and the enforcing targets (`enforced_on`).
Tables are `Table` entities with ids of the form `<database>.<table>`.

### How validation is reported

| Command | Output | Exit codes | Toolchain |
| --- | --- | --- | --- |
| `authztools config --config F` | resolved paths, JSON on stdout | 0 valid, 2 refused | no |
| `authztools lint cedar …` | text lines `path:line: severity CODE: message` | 0, 1 error | yes |
| `authztools report --config F --out D` | `D/report.json` (schema-validated, deterministic), `findings.sarif`, Markdown, HTML | 0 pass, 1 verdict fail, 2 refused, 3 toolchain | yes |

`report` is the complete check: it runs Cedar lint, invariant proofs,
hygiene and every configured translator with its soundness proof, and is
what the shared `authz-check.yml` workflow runs. `report.json` has:

- `verdict`: `status` (`pass`/`fail`) and `reasons[]` with a `code`
  (`property-violated`, `property-unknown`, `property-error`,
  `property-not-run`, `insufficient-assurance`, `error-finding`,
  `untranslatable-unacknowledged`, `drift`, `waiver-expired`) and the
  `ref` of the property, finding or target;
- `findings[]`: `rule_id` (for example `L3`, `DW-TP-1`), `level`
  (`error`/`warning`/`note`), `message`, optional `location`
  (`path`, `start_line`), `hole_class`, `target`;
- `properties[]`: `id`, `title`, `kind`, `result` (`holds`, `violated`,
  `unknown`, `error`, `not-run`), and assurance.

`lint cedar` has no machine-readable output, so `dpspec` uses `report`.

### Design

**D1. Reference the `authztools.yaml`, not individual files.** An
`accessPolicy` component's `spec.policies[].path` names an
`authztools.yaml` in the product repository. FR-008 and FR-024 change
from "policy definition file" to "authztools configuration". Several
components may share one configuration.

**D2. Role matching (FR-024, second half).** An ODCS role matches a
Cedar principal of the Lake Formation target's `principal_type` with the
same id. The ODCS `access` value (`read`, `write`) must be an action in
the target's `permissions` table. Using `effective_access`, a role
covers a contract when it is granted that action on at least one of the
contract's tables. A contract table matches a `Table` entity whose id
ends in `.<physicalName>` (the database is a binding value, so it is not
compared).

**D3. Validation (FR-025).** When `authztools` is on `PATH`, lint runs
`authztools report --config <file> --out <temp dir>` once per referenced
configuration and maps `report.json`. `--authz-bundle <dir>` reuses a
bundle that CI already produced (the `authz-bundle` artifact of
`authz-check.yml`), so the proofs do not run twice. `--no-authz` skips
the call and reports `ACC100`.

**D4. Lake Formation tag ownership** (decided: option a). Both tools write LF-Tag
assignments. The `dpspec` aws-lakehouse translator writes
`aws_lakeformation_resource_lf_tag` per column and table for
sensitivity, regulation and domain. The `authztools` Lake Formation
translator always writes LF-Tags, tag assignments and tag-policy grants
from the entity snapshot, and its soundness proof (I6) assumes those
assignments. Both applied to the same tables would overwrite each
other. Options:

- (a) `authztools` owns everything in Lake Formation. `dpspec` stops
  emitting tag assignments when a product references an
  `authztools.yaml` with a `lakeformation` target, and instead generates
  or checks the `Table`/`Column` entities (classification, PII, domain)
  from the ODCS contract, so the contract stays the source of the
  attributes.
- (b) `dpspec` owns tags and `authztools` only grants. Needs an upstream
  option to skip assignments, and weakens I6, which then assumes
  externally managed tags.
- (c) Keep both and check that they agree (lint compares the contract's
  classification with the snapshot's). Still two writers of the same
  resources.

Recommended: (a), with the snapshot check as a first step.

### `ACC` rules

| ID | Severity | Title | When |
| --- | --- | --- | --- |
| ACC001 | error | Access policy configuration not found | unchanged: the path does not exist in the repository |
| ACC002 | error | Not a valid authztools configuration | `authztools config` exits 2 (runs without the toolchain) |
| ACC010 | error | Contract role not covered by the access policy | an ODCS role has no matching principal, or the principal has no grant of the role's `access` on the contract's tables |
| ACC011 | warning | Principal has access but is not a contract role | a principal is granted access to a contract table but is not listed in the contract's `roles` |
| ACC012 | warning | Role access level not mapped | the ODCS `access` value is not an action in the target's `permissions` |
| ACC100 | warning | Access policies not validated | `authztools` missing, toolchain mismatch (exit 3), or `--no-authz`; the message says which |
| ACC101 | error | authztools refused the configuration | `report` exits 2 |
| ACC110 | error / warning / info | authztools finding | one per `findings[]` entry; level maps error→error, warning→warning, note→info; message is prefixed with the `rule_id`; location is the finding's `location` |
| ACC120 | error | authztools verdict failed | one per `verdict.reasons[]` entry other than `error-finding` (already reported as ACC110), naming the property or target |

ACC010 to ACC012 need `effective_access`, so they run only when a report
is available; without one, ACC100 covers them. If a configuration sets
`effective_access: false`, they are skipped with an info finding.

### Upstream gaps (for `authorization-aidlc-tools`)

- `lint cedar` has no JSON or SARIF output, so a fast check without the
  proofs is not machine-readable.
- No way to declare the roles a policy covers; coverage is derived from
  the snapshot.
- The Lake Formation translator takes one `catalog_id` and expects Glue
  databases; support for S3 Tables catalogs
  (`<account>:s3tablescatalog/<bucket>`), which `dpspec` targets, is
  unverified.
- No option to leave tag assignments to another tool (only relevant to
  D4 option b).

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

## R6: `authztools` Lake Formation output in a `terraform-aws-lakehouse` account

**Status**: decided (2026-12-24): option (A). Follows R4 decision D4
(dptools-f9n.13). Evidence: the Terraform `authztools report` emitted for
`examples/master-data/policies/customer-360` (authztools 0.1.1), and
`terraform-aws-lakehouse` at `edfe334`.

`terraform-aws-lakehouse` is itself a complete Lake Formation access system:
it owns the data lake settings, an LF-Tag vocabulary (`<prefix>-tenant-*`,
`-zone`, `-sensitivity`, `-reg-*`, `-domain`, `-rf-*`, `-meta`), fail-closed
database labels, persona grants by tag expression, and row filters. The
`authztools` Lake Formation translator is a second complete system. Applied
to the same account, they collide:

| # | Collision | `authztools` 0.1.1 emits | The module | Effect |
| --- | --- | --- | --- | --- |
| C1 | Data lake settings | `aws_lakeformation_data_lake_settings` with exactly the listed admins (authoritative) | `modules/account-settings` owns the same resource | Each apply removes the other's admins and read-only admins |
| C2 | Tag assignments | plural `aws_lakeformation_resource_lf_tags` on databases, tables, and columns | plural on databases (its labels); writer pipelines use the singular on tables | The plural replaces every tag on the resource: it strips the module's tenant, zone, sensitivity, regulation, and row-filter tags, which breaks the module's grants and fail-closed defaults (R3) |
| C3 | Catalog | one `catalog_id` (the account) for tag definitions and resources | tables live in `<account>:s3tablescatalog/<bucket>`, one catalog per zone | Assignments and grants address the wrong catalog |
| C4 | Database names | entity ids in the snapshot (`consumption`) | namespace = tenant name, a binding value | Platform names inside the policy, against FR-009 |
| C5 | Tag keys | creates its own keys (`domain`, `sensitivity`, …) | its own vocabulary | Two vocabularies for one meaning; key quota |
| C6 | Grants | grants on its own keys | persona grants on the module keys | Lake Formation unions grants, so module readers keep access the policy does not show, and the I6 proof does not see them |

Current state after D4: dpspec writes no LF-tags for the example's tables, so
in a lakehouse account they keep the database's fail-closed labels. Nothing is
readable too early, but `customer-360-reader` gets no access until this is
resolved.

### Options

- **(A) `authztools` is the Lake Formation authority, adapted to the module.**
  Upstream changes to `authztools`: no data lake settings (C1); singular tag
  assignments on tables and columns only, never databases (C2); a catalog per
  database (C3) and database names from a variable or binding (C4); existing
  tag keys referenced, not created, so the config maps attributes onto the
  module vocabulary (C5); module persona grants declared as account facts so
  the proof covers them (C6). dpspec stays as after D4. Most work, upstream;
  one writer per resource.
- **(B) The module and dpspec own Lake Formation; `authztools` verifies.**
  dpspec tags tables again in lakehouse accounts, as before D4. The
  `authztools` project uses the module's keys, deploys nothing to Lake
  Formation there, and its report proves the policy over the module's grants
  given as account facts. Partly reverses D4, for this target only. Least
  work; fine-grained rules beyond the module's (for example column rules on
  attributes other than sensitivity) cannot be enforced.
- **(C) `authztools` replaces the module's Lake Formation governance.** The
  module gains a switch that turns off its tags, labels, and grants, and keeps
  storage, catalogs, and settings. Large module change; drops its persona
  model and `lfverify` coverage.

Decided: (A), because it keeps D4's single writer and the formal proof
over everything that grants access. Until it lands, keep the current
fail-closed state and do not deploy `authztools` Lake Formation output to a
lakehouse account. If enforcement is needed sooner, (B) is the interim.
