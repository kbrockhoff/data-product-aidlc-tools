# Implementation Plan: Data Product Specification and Translation

**Spec**: [spec.md](spec.md) | **Intent**: [intent.md](intent.md)
**Date**: 2026-12-09 | **Status**: Draft

## Summary

Build `dpspec`, a Python CLI that loads a product's ODPI ODPS, Bitol ODPS,
ODCS, component, and binding files into one resolved model with source
positions, then runs rules, diffs, tests, and translators over that model.
Checks are rules in a registry with stable IDs. Translators are separately
packaged plugins found through Python entry points and loaded only from an
allow list. The MVP ships two translators, AWS lakehouse and dbt, and the
release artifacts that the reusable workflow, also in this repository, installs.

Work is ordered by the spec's user stories: lint and layer checks first (P1),
then diff and translate (P2), then tests, release for the reusable workflow,
and the third-party plugin proof (P3).

## Technical Context

| Item | Decision |
| --- | --- |
| Language | Python 3.12 or later |
| Packaging | `uv` workspace with a lockfile. One package for the core, one per MVP translator |
| CLI framework | Typer (on Click) |
| YAML loading | `ruamel.yaml` in round-trip mode, which keeps line and column for every node (FR-033) |
| Schema validation | `jsonschema` with Draft 2020-12 (ODPI ODPS) and Draft 2019-09 (Bitol ODPS, ODCS) validators, compiled once per run (research R2) |
| Internal model | Pydantic v2 models built from the validated documents |
| Test runner | `datacontract-cli[duckdb,athena]~=1.2.12` behind an internal runner interface, with DuckDB for fixtures (FR-051) and Athena for live tests (research R1) |
| dbt validation | `dbt-core~=1.12.8` with `dbt-duckdb~=1.11.1`, running `dbt parse` on generated projects (FR-052, research R5) |
| Terraform validation | `terraform validate` on generated AWS lakehouse output, with no backend and no credentials |
| Testing | `pytest`, golden-file tests, and a mutation suite of deliberately broken products |
| Lint and types | `ruff` and `pyright` in strict mode for the core |
| Release | Versioned wheels attached to GitHub Releases, built in CI with provenance attestations (FR-074, NFR-004) |
| Target platforms | macOS and Linux for development, `ubuntu-latest` GitHub-hosted runners for CI |
| Performance goal | Lint of 100 products in under 30 seconds (NFR-003, SC-009) |

No `principles.md` exists in this repository yet. The gates below come from
the spec's non-functional requirements instead.

## Gates

| Gate | How the plan meets it |
| --- | --- |
| Standards unmodified (FR-002) | Official schemas are vendored byte for byte with a checksum file. The strict profile is a separate, generated schema. |
| Offline and credential-free (FR-021, NFR-001) | Only `test --level live` and `lint --fetch` use the network. Everything else reads local files and the reference cache. |
| Deterministic (FR-034, FR-062) | Sorted iteration everywhere, no timestamps in output, a fixed YAML and JSON emitter configuration, and golden-file tests that run twice. |
| Fail closed (FR-065, FR-066) | The coverage report is computed before files are written. Any `unsupported` access, classification, or retention entry aborts before writing. |
| No checks outside the CLI (FR-030, FR-071) | The reusable workflow only installs `dpspec` and calls it. Annotation output is a CLI format. |
| Supply chain (NFR-004) | `uv.lock` is committed, actions are pinned to commit SHAs, and plugins load only from the allow list. |

## Architecture

```text
             files in a product repository
                          |
                    [ loader ]  ruamel.yaml, keeps positions
                          |
               [ schema validation ]  official, then strict profile
                          |
                    [ resolver ]  contracts, components, ports, policies,
                          |       pinned git references from the cache
                          v
                  Resolved model  (products, ports, contracts, components,
                          |        bindings, each node with file:line)
     +----------+---------+---------+------------+
     |          |                   |            |
  [ rules ]  [ diff ]           [ test ]    [ translate ]
     |          |                   |            |
     +----------+------- Findings --+     Files + coverage report
                          |
                   [ reporters ]  text, json, github
```

### Loader and resolved model

- The loader reads every product directory under the given root. A directory is
  a product when it holds `product.bitol.yaml` or `product.odpi.yaml`.
- Each YAML node keeps its file, line, and column. Findings point to a JSON
  Pointer in the document, which the reporter turns into a line.
- The resolver builds an index by product ID, contract ID, and port. It then
  links ODPI contract and access profiles to ODCS contracts and Bitol ports, and
  components to the documents that reference them.
- References to other repositories have the form
  `git+https://<host>/<org>/<repo>@<tag-or-sha>#<path>`. They resolve from a
  cache in `${XDG_CACHE_HOME}/dpspec/repos`. `lint --fetch` fills the cache. A
  branch name is an error (FR-022).
- The model is built once per command and shared by every rule, so 100
  products are parsed and validated once.

### Rules

- Each rule is a function registered with an ID, family, default severity,
  description, and documentation text. Rule reference pages are generated from
  this registry (NFR-005).
- Rule ID families:

  | Prefix | Family | Spec |
  | --- | --- | --- |
  | `SCH` | Official schema | FR-002, FR-016 |
  | `STR` | Strict profile | FR-016 |
  | `REF` | References and cycles | FR-017, FR-022 |
  | `LAY` | Layer consistency and mappings | FR-003, FR-011 to FR-015 |
  | `POL` | Organization policy | FR-019 |
  | `NEU` | Neutrality | FR-020 |
  | `ACC` | Access policy references and results | FR-008, FR-024, FR-025 |
  | `CMP` | Compatibility | FR-040 to FR-044 |
  | `TRN` | Translation coverage and check | FR-064 to FR-067 |
  | `TST` | Test results | FR-050 to FR-053 |

- IDs are never reused. A retired rule keeps its ID, and its documentation page
  marks it retired.
- Configuration lives in `dpspec.yaml` at the repository root: policy rule
  settings, severity overrides, the failure threshold, the translator allow
  list, and suppressions. Each suppression needs `rule`, `path`, and `reason`
  (FR-023).

### Strict profile

The official ODPI ODPS 4.2 schema accepts unknown nested fields. A build script
in `tools/` generates a strict schema for each standard by adding
`additionalProperties: false` wherever the standard defines the object's
fields, plus fields the specification prose defines but the schema omits, such
as `license.en`. The generated schemas are committed, and CI checks that they
match the script's output. Strict findings use the `STR` prefix so they are
never confused with official schema failures.

### Layer mappings

The status, SLA, and quality mappings in spec FR-011 to FR-013 are data, in
`mappings.yaml` inside the core package. Lint findings cite the mapping entry
they used. SLA comparison converts units first, through a table covering
`millisecond` to `year` and `percent`.

### Components and bindings

- `schemas/data-component/v1.json` defines `kind: DataComponent` with
  `apiVersion: dpspec/v1` and a `type` of `transformation`, `schedule`,
  `storage`, `accessPolicy`, or `observability`. Each type has its own
  subschema. None includes platform syntax (FR-006).
- `accessPolicy` holds sensitivity, regulations, permitted purposes, and a list
  of policy references. Each reference is the path of an `authztools.yaml`
  inside the product repository (FR-008, research R4).
- `schemas/binding/v1.json` defines a binding: `target`, `environment`, a
  target-specific `settings` object validated by the translator's own schema,
  and `secretRefs`, whose values must look like references. A value that looks
  like a secret is an error (FR-009).
- Both schemas are published in the repository and packaged with the core.
- The technical layer links a component with an `authoritativeDefinitions`
  entry of type `dpspecComponent` and a url of the form
  `dpspec:components/<name>.component.yaml`. The `dpspec:` scheme keeps the url
  a valid absolute URI, as the standards' schemas require (`format: uri`).

### Access policy integration

Designed in research R4. Each policy reference names an `authztools.yaml`.

- `ACC001` checks that the path exists and `ACC002` that
  `authztools config --config <file>` accepts it. That call needs no
  toolchain.
- For content validation (FR-025), lint runs
  `authztools report --config <file> --out <temp dir>` once per referenced
  configuration when `authztools` is on `PATH`, and maps `report.json`:
  each finding becomes `ACC110`, each failed verdict reason other than
  `error-finding` becomes `ACC120`, and a refused run (exit 2) is `ACC101`.
  `--authz-bundle <dir>` reads an existing bundle instead (for example the
  `authz-bundle` artifact of the shared `authz-check.yml` workflow), and
  `--no-authz` skips the call. A missing CLI, a toolchain mismatch (exit 3) or
  `--no-authz` gives `ACC100`, with the reason in the message.
  Only the `lint` command runs `authztools` by default; the library default
  and the lint that `translate` and `test` run first do not, so they stay
  fast and need no toolchain. `DPSPEC_AUTHZTOOLS` names the command when it is
  not on `PATH`. A bundle counts only when its recorded `source-schema`,
  `source-policy`, and `entity-snapshot` sha256 match the current files. The
  reusable workflow's `authz-bundle-artifact` input downloads a bundle and
  passes it. `authztools` 0.1.1 exits 1 without a report when it refuses a
  target config; that is `ACC101` too.
- Role match (FR-024): an ODCS role matches a principal of the Lake Formation
  target's `principal_type` with the same id, and its `access` must be an
  action in the target's `permissions` (`ACC012`). From `effective_access`, a
  role covers a contract when it has that action on at least one contract
  table; a contract table matches a `Table` entity whose id ends in
  `.<physicalName>`. An uncovered role is `ACC010`, and a principal with
  access that is not a contract role is `ACC011`. These rules need a report;
  without one, `ACC100` covers them.
- Snapshot check (decision D4, no toolchain): for a project with a
  `lakeformation` target, every contract table needs a `Table` entity and
  every column a `Column` entity `<table id>.<column>` (`ACC021`). Their rank
  attributes, found through the target's table- and column-level rank tags,
  must equal the contract's classification; a table's is the most restrictive
  of its columns and the component's `sensitivity`, and a missing
  classification is the highest rank (FR-066). A mismatch, or a
  classification with no tag value, is `ACC022`; an unreadable project,
  target config, or snapshot is `ACC020`.

### Diff

`diff --base <ref>` loads the base version of each changed file with
`git show <ref>:<path>`, without checking anything out, and builds a second
model. A comparator walks contracts by ID, then schema objects and properties
by name, and classifies each change with the FR-040 table. Business changes
come from ODPI pricing, license, and SLA fields (FR-042). Consumers come from
input ports in the same repository, and the report always says that other
repositories were not checked (FR-043).

- A contract counts as published when an output port of a product whose ODPI
  status is `production` or `sunset` names it, at the base or at the head
  (FR-044). Schema changes are judged on every contract; SLA weakening only
  on published ones.
- SLA properties are matched by property, element, and `outputPort` custom
  property, and compared in base units. The direction of each ODCS SLA
  property is in `mappings.yaml` under `contractSla`. A change to a property
  without a direction, or in a unit diff cannot convert, is `CMP004`, a
  warning for review.
- Type changes are breaking except `integer` to `number`, removing a type
  option, and growing `physicalType` parameters such as `varchar(n)` or
  `decimal(p, s)`. Adding an enum to a property that had none is breaking.
- A deleted contract file is `CMP005`, a warning. A contract file that keeps
  its path but changes its `id` is `CMP006`, an error: consumers name
  contracts by id. A contract file that still exists but no longer loads is
  left to lint.
- Changing a schema object's or property's effective physical name
  (`physicalName`, or `name` when there is none) is breaking, as is adding a
  `logicalType` to an untyped property.
- Whether a product is published is read from the same language of the
  business document that lint reads: `en`, or else the first.
- Consumers are listed from the dependencies of both models, so a consumer
  of a removed or renamed contract is still listed.
- Rules: `CMP001` breaking without a major increment (error), `CMP002`
  accepted, `CMP003` compatible, `CMP004` SLA direction unknown, `CMP005`
  removed, `CMP010` business change, `CMP020` affected consumer, `CMP021`
  other repositories not checked. Text output groups them into technical,
  business, and consumer sections.

### Test

- **Fixture**: points `datacontract-cli` at CSV or Parquet files in
  `tests/fixtures/<contract>/<object>` with a local DuckDB server, runs the
  contract's quality rules, and maps each check to a finding by its
  `qualityId`. Rules without an `id`, `text` rules, non-native `custom` rules,
  and rules hit by datacontract-cli#1876 are reported as `not run` (research
  R1).
- Implemented in `dpspec.testing`: `prepare.py` builds the copy of the
  contract that is run, `fixture.py` runs it and maps checks to findings, and
  `run.py` selects the level. Fixtures are found at
  `<product>/tests/fixtures/<contract file stem>/<object>.csv` (or
  `.parquet`). datacontract-cli is the optional extra `dpspec[test]`.
- Rules: `TST001` quality rule failed, `TST002` schema check failed (required,
  enum, unique, primary key, relationship), `TST003` check could not be
  evaluated, `TST004` not run (text rules, or no check produced), `TST005`
  rule without an id, `TST006` not run because of datacontract-cli#1876,
  `TST007` failed at warning severity, `TST010` passed. Tests stop when lint
  has errors.
- **Translation**: runs each MVP translator for the products under `examples/`,
  compares with the committed output under `examples/*/generated/`, and runs
  `terraform validate` and `dbt build` or `dbt parse`.
- **Live**: runs the same checks against Athena with short-lived credentials
  from the environment (OIDC in CI). The role reads product data only, and
  writes only to the query result location named in the binding. No product
  data is changed.

### Translator interface

```python
class Translator(Protocol):
    name: str  # "aws-lakehouse"
    version: str  # translator package version
    binding_schema: dict  # JSON Schema for binding.settings
    features: list[Feature]  # what it can express, for `targets`

    def translate(self, model: ResolvedProduct, binding: Binding) -> TranslationResult: ...


@dataclass(frozen=True)
class TranslationResult:
    files: dict[PurePosixPath, bytes]  # relative output path -> content
    coverage: list[CoverageEntry]  # feature, location, status, reason
```

- The core finds translators through the `dpspec.translators` entry point group
  and loads only names on the allow list in `dpspec.yaml` (FR-061).
- The core, not the translator, adds file headers (FR-063), checks coverage
  (FR-065), writes files to a staging directory, and moves them into place only
  if nothing failed.
- `translate --check` runs the same steps into a temporary directory and
  compares with the committed output (FR-067).
- `ResolvedProduct` and `CoverageEntry` are versioned with the core. A
  translator declares the range of interface versions it supports.
- Implemented in `dpspec.translate`: `api.py` (the protocol, `Binding`,
  `TranslationInput`, `CoverageEntry` with a `Category`), `registry.py`
  (entry points and allow list), and `run.py` (the run).
- The allow list is `translators.allow` in `dpspec.yaml`. Without it, only the
  first-party translators are allowed, and only when they come from their own
  distributions (`dpspec-aws-lakehouse`, `dpspec-dbt`). A translator that is
  not allowed is never imported.
- `translate` lints first and skips a product with lint errors (`TRN009`),
  because translators take a validated model.
- Output goes to `<product>/generated/<target>/<environment>/`, which belongs
  to the generator: files the translator no longer writes are removed. Next
  to the files the core writes `dpspec-coverage.json` with every coverage
  entry, including `translated` ones.
- Any error finding means nothing is written for any product. Otherwise all
  outputs are staged in a temporary directory under the root, and each output
  directory is moved aside and replaced. If any move fails, every directory is
  restored, so a run writes everything or nothing.
- An output directory that no binding produces any more, for example after a
  binding was renamed or deleted, is `TRN010` in `--check` and is removed by
  `translate`.
- Rules: `TRN001` unsupported access, classification, or retention feature
  (error that configuration can neither downgrade nor suppress), `TRN002`
  other unsupported feature, `TRN003` approximated, `TRN004` out-of-date file
  in `--check`, `TRN005` invalid binding settings, `TRN006` no allowed
  translator for the target, `TRN007` invalid output path, `TRN008`
  translator failed, `TRN009` product has lint errors, `TRN010` output
  directory without a binding.

### AWS lakehouse translator

It writes Terraform that consumes the `terraform-aws-lakehouse` module's
outputs and does not change the module:

- One `aws_s3tables_table` per ODCS schema object, in the tenant namespace and
  zone given by the binding and the storage component, with an Iceberg schema
  built from the ODCS logical and physical types. Each table has
  `prevent_destroy` and ignores later `metadata` changes, because the provider
  replaces a table on any schema change (research R3).
- `aws_lakeformation_resource_lf_tag` (singular) assignments per column and
  table for the module's vocabulary: `<prefix>-sensitivity` from ODCS
  classification, `<prefix>-reg-<regulation>` from the access policy component,
  and `<prefix>-domain` from the product domain. The table tag is the most
  restrictive column value. The plural resource is never used, because it
  removes tags set by others.
- Nested types, partitioning, and sort order are `unsupported` in this target
  for now, and schema evolution is `approximated`.
- The binding gives the name prefix, tenant, zone mapping, and a
  classification-to-sensitivity map. The default map is the identity over
  `public`, `internal`, `confidential`, and `restricted`, which matches the
  module defaults and the examples.
- A classification or regulation with no entry in the map is `unsupported` and
  fails the run (FR-065, SC-005). A column with no classification gets the
  tenant ceiling, which is the module's own fail-closed default (FR-066).
- Snapshot retention is `approximated` through table snapshot management.
  Row-level retention is `unsupported`, which fails the run.

Implementation notes (package `dpspec-aws-lakehouse`):

- The output is a Terraform module with two inputs, `tenant` (one entry of
  the module's `tenants` output) and `lf_tag_vocabulary`, so it uses the
  per-tenant namespaces, catalog IDs, and table buckets without changing the
  module.
- Tables come from storage components: every table-shaped schema object of
  the contracts a storage component applies to. Document-shaped objects, such
  as an API contract, are not tables.
- Regulation tags use `for_each` over the vocabulary's regulations, with
  `yes` for the access policy component's regulations and `no` otherwise.
  Columns are tagged first, then the table gets the most restrictive values.
- `maintenance_configuration` sets both compaction (S3 Tables default 512 MB)
  and snapshot expiry, because the provider requires both. Checked with
  `terraform validate` against provider 6.x.
- Fine-grained policies and permitted purposes are reported as unsupported
  in category `other` (`TRN002`), not `access`: they are applied by
  `authorization-sdlc-tools`, so they must not fail every translation.
- When an access policy component that applies to a contract references an
  `authztools.yaml` with a `lakeformation` target, `authztools` owns the
  LF-Tags, tag assignments, and grants of that contract's tables (research
  R4, decision D4). The translator then writes no LF-tag resources for them,
  only a comment in `lf_tags.tf`, and records one `approximated`
  classification entry per table that names the project. It does not map
  their classifications, so an unknown one cannot fail the run here; lint's
  `ACC022` reports it. A project it cannot read fails lint (`ACC020`), and
  translate refuses the product.

### dbt translator

It writes a dbt project fragment:

- `sources.yml` from input ports and their contracts.
- Model property files with `contract: {enforced: true}`, column data types,
  constraints for required and primary-key properties, and `data_tests` from
  ODCS library quality rules.
- Model meta with classification, plus `access` and `group` from the access
  policy component. Fine-grained policies are not translated, and their
  coverage entry is `unsupported` with a pointer to `authorization-sdlc-tools`.
- Custom SQL quality rules as singular tests.
- Generated YAML follows dbt 1.12 rules: settings under `config:`, `data_tests:`
  with `arguments:`. Quality metrics map to built-in tests where possible, and
  to a small set of generic tests the translator writes into the project,
  including one for percentage thresholds (research R5).

Implementation notes (package `dpspec-dbt`):

- Models are the schema objects that transformation components write; the
  model SQL stays in the dbt project. Sources are input ports with a
  contract; an input port without one is `TRN002`.
- One generic test, `dpspec_odcs_metric`, covers every library metric the
  built-in tests cannot (thresholds, percentages, patterns, several columns,
  row counts). `sql` rules become singular tests, and `text` rules go into
  the model description.
- dbt cannot enforce classification or data access, so both are
  `approximated`: classification is recorded as meta and tags, and the model
  access level comes from the access policy component.

### Golden files and validators

The translator output for `examples/` is committed under each product's
`generated/` directory, as a product repository would commit it. Those files
are the golden files: CI runs `translate examples --check`, and
`tests/unit/test_golden.py` does the same offline. `tools/validate_targets.py`
runs `terraform validate` on the AWS lakehouse output and a throwaway dbt
project on the dbt output. It uses `dbt build` with the product's CSV
fixtures when there are any, so enforced contracts and data tests run on
DuckDB, and `dbt parse` otherwise.

### Reporters

- `text`: for people. Groups findings by file.
- `json`: one document conforming to `schemas/output/v1.json` (FR-031).
- `github`: workflow command lines (`::error file=...,line=...::`), which the
  reusable workflow uses to annotate pull requests.

Exit codes are `0` with no findings at or above the threshold, `1` with
findings, and `2` for tool or usage errors (FR-032).

## Project Structure

```text
pyproject.toml                    # uv workspace root
uv.lock
dpspec.yaml                       # this repository's own configuration
packages/
  dpspec/                         # core: CLI, loader, rules, diff, test, translate API
    src/dpspec/
      cli.py
      config.py
      model/                      # loader, positions, resolver, reference cache
      rules/                      # one module per rule family
      mappings.yaml
      diff/
      testing/                    # fixture and live runners
      translate/                  # interface, registry, coverage, headers, check
      report/                     # text, json, github
      schemas/                    # vendored official, strict, component, binding, output
  dpspec-aws-lakehouse/           # MVP translator
  dpspec-dbt/                     # MVP translator
tools/
  build_strict_schemas.py
  vendor_schemas.py               # fetch pinned versions, write checksums
  gen_docs.py                     # rule, extension, and translator reference pages
examples/                         # fictional products, extended in phase 2
tests/
  unit/
  mutation/                       # one broken copy per rule family
  third_party/                    # sample out-of-tree translator (SC-006)
docs/
  reference/                      # generated
  adopting.md                     # for product repositories and the workflow
.github/workflows/
  ci.yml
  release.yml
```

## Phases

Each phase ends with something usable and its own pull request.

### Phase 0: Research

| ID | Question | Output |
| --- | --- | --- |
| R1 | Can `datacontract-cli` lint and test ODCS 3.2.0 here, and is wrapping it cheaper than our own fixture runner? | A decision and a short write-up. If adopted, it is used for `test` only. Lint stays native, because it needs our positions and rule IDs. |
| R2 | Which official schema files and draft versions do the three standards publish at the pinned versions? | `tools/vendor_schemas.py` and checksums |
| R3 | Does the AWS provider version used by `terraform-aws-lakehouse` support Iceberg schemas on `aws_s3tables_table`, and LF-tags on its tables and columns? | A supported-feature table for the translator |
| R4 | How does `authorization-sdlc-tools` name policy files, state covered roles, and report validation from the command line? | An interface note and an `ACC` rule design. Decided 2026-12-24 (research R4). |
| R5 | Which dbt-core version to pin, and how `data_tests` and model contracts handle the ODCS logical types | A type mapping table |

### Phase 1: Lint core (US1, P1)

- Workspace, CI skeleton, vendored schemas, strict profile build.
- Loader with positions, resolver, `REF` rules, and cycle detection.
- `SCH`, `STR`, `POL`, and `NEU` rules, the configuration file, and
  suppressions.
- `init`, `lint`, and the three reporters, plus the output JSON Schema.
- Done when all seven examples lint clean (SC-001), the mutation suite catches
  one fault per rule family (SC-010), and `init` output lints clean.

### Phase 2: Layers, components, and access (US2, P1)

- `mappings.yaml` and the `LAY` rules.
- Component and binding schemas, and component links from the technical layer.
- `ACC` rules: policy path checks and the `ACC100` warning. The role match and
  validation call (research R4) follow as a separate task.
- Extend `examples/master-data` (Customer 360) into the acceptance product:
  it already has input ports and two contract-backed output ports, and it
  gains transformation, schedule, storage, and access policy components, two
  bindings, a placeholder policy file, and fixtures.
- Done when spec user story 2's scenarios pass and the extended example meets
  the first half of SC-002.

### Phase 3: Compatibility (US3, P2)

- Base-ref model loading, the comparator, business-change reporting, and the
  consumer list.
- Done when each FR-040 change kind is classified correctly with and without a
  major version increment.

### Phase 4: Translation (US4, P2)

- Translator interface, registry, allow list, staging, headers, coverage, and
  `--check`. `targets`.
- AWS lakehouse and dbt translators, golden files, and validator runs.
- Done when SC-002, SC-004, SC-005, and SC-008 pass.

### Phase 5: Tests (US5, P3)

- Fixture runner (or `datacontract-cli`, per R1), then the live runner for
  Athena.
- Done when spec user story 5's scenarios pass on the acceptance product and a
  non-production account.

### Phase 6: Release and adoption (US6, P3)

- `release.yml` builds and attests the wheels and attaches them to a GitHub
  Release.
- `docs/adopting.md` documents installing a pinned release, the reusable
  workflow, the `github` reporter, exit codes, and the configuration file
  (FR-074).
- The reusable workflow `.github/workflows/dpspec.yml` lives in this
  repository (decision changed 2026-12-10). It downloads the pinned release
  wheels, checks them against `SHA256SUMS` and their attestations, installs
  them with `uv tool install`, and runs `lint`, then `diff`, fixture tests,
  and `translate --check` with `--format github`. Later steps run only when
  lint passes. Product selection for FR-072 is the CLI's `--affected-since`
  option on `test` and `translate`, so the workflow holds no logic of its
  own. A product is affected when a file under its directory changes, when a
  file its components point to elsewhere changes (`code.path`, policy paths),
  or when it consumes an affected product; a `dpspec.yaml` change affects all.
  `ci.yml` calls it on `examples/` with `source-ref`, which installs
  dpspec from the commit under test instead of a release. SC-007, adoption by
  a separate repository using only the documentation, is checked after the
  first release.
- Implemented with release-please (changed 2026-12-10 from hand-pushed
  tags): `release-please-config.json` and `.release-please-manifest.json`
  define the three packages, each tagged `<package>-v<version>`. On pushes to
  `main`, `release.yml` keeps a release pull request current and refreshes
  `uv.lock` on it, because release-please cannot update the workspace
  versions in the lockfile. When a release is created, it runs CI and the
  performance job, builds every package from the tagged commit, checks the
  tag with `tools/release_tag.py`, smoke-tests the wheels outside the
  workspace, and attaches the package's wheel, sdist, and `SHA256SUMS` with
  build provenance attestations. The secret `RELEASE_PLEASE_TOKEN` is
  required, so the release pull request and its `uv.lock` commit trigger CI;
  the workflow fails early without it.
- PyPI (added 2026-12-11, after the repository was made public): the `pypi`
  job downloads the files attached to each new GitHub Release, checks them
  against `SHA256SUMS`, and uploads them with trusted publishing from the
  `pypi` environment, `dpspec` first because the translators require it.
  PyPI records PEP 740 attestations. Each package has its own README and a
  copy of `LICENSE`, and a unit test keeps the copies identical.
- `tools/gen_docs.py` generates `docs/reference/` (CLI, rules, extensions,
  translators), and a unit test fails when the pages are stale.
- `tools/perf_lint.py` lints 100+ copies of the examples with rewritten ids;
  `performance.yml` runs it weekly, on demand, and before each release.

### Phase 7: Third-party translator (US7, P3)

- `tests/third_party/` holds a translator package installed from outside the
  workspace. CI installs it, adds it to the allow list, and runs it.
- Done when SC-006 passes, and a translator missing from the allow list is not
  loaded.

## Testing Strategy

| Level | What | Where |
| --- | --- | --- |
| Unit | Loader positions, resolver, each rule, unit conversion, comparator | `tests/unit` |
| Mutation | One broken product per rule family, each caught by exactly the intended rule | `tests/mutation` |
| Golden | Translator output for every example and binding, committed under `examples/*/generated/` and checked with `translate --check` | `tests/unit/test_golden.py`, CI |
| Validator | `terraform validate`, and `dbt build` on fixtures or `dbt parse`, on the committed output | `tools/validate_targets.py`, CI |
| Performance | 100 generated products, lint timed on a GitHub-hosted runner | CI, weekly and on release |
| Live | Live tests against a non-production account | Manual or scheduled workflow |

## Risks

| Risk | Mitigation |
| --- | --- |
| Standards publish patch releases that change schemas | Vendored and pinned. Upgrades go through `tools/vendor_schemas.py` and review (NFR-006). |
| `authztools report` needs its pinned toolchain and runs proofs, so it is slow | `--authz-bundle` reuses the bundle CI already produced, `--no-authz` skips it, and a missing toolchain degrades to the `ACC100` warning. |
| `authztools` 0.1.1 Lake Formation output collides with `terraform-aws-lakehouse` (settings, plural tag resources, catalogs, keys, grants) | Research R6, option (A): adapt `authztools` upstream. Until then, do not deploy its Lake Formation output to a lakehouse account; tables stay fail closed. |
| `dpspec` and `authztools` both write Lake Formation tag assignments | `authztools` owns Lake Formation (research R4, D4). The aws-lakehouse translator stops writing tag assignments for products whose policy has a `lakeformation` target, and lint checks the snapshot's table and column attributes against the contract. |
| The AWS provider cannot set Iceberg schemas or column LF-tags on S3 Tables | R3 first. Report gaps as `unsupported`, which fails closed rather than writing partial grants. |
| Strict profile rejects valid documents that use fields only the prose defines | Prose fields are listed explicitly in the build script, and each has a test. |
| Line numbers lost for findings in deeply nested or anchored YAML | Fall back to the nearest parent node with a position. Test with anchors and aliases. |
| Lint is too slow at 100 products | Compile validators once and build the model once. The weekly performance job catches regressions. |

## Out of Scope for This Plan

Policy formats
and their translation (`authorization-sdlc-tools`), a contract registry, and
the later-phase targets listed in the spec.
