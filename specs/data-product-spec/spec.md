# Feature Specification: Data Product Specification and Translation

**Spec ID**: `data-product-spec`
**Created**: 2026-12-09
**Status**: Draft (clarified 2026-12-09: questions 5, 6, and 7; amended
2026-12-09: `authorization-sdlc-tools` not yet implemented, FR-024 role check
deferred; amended 2026-12-09: FR-014 coverage and port-scoped SLA values;
amended 2026-12-10: the reusable workflow lives in this repository; amended
2026-12-24: `authorization-sdlc-tools` released as `authztools`, policies are
referenced as `authztools.yaml` projects, FR-024 role check and FR-025
validation defined, `authztools` owns Lake Formation tags and grants)
**Input**: [intent.md](intent.md) (draft, 2026-12-07)

## Overview

Data product teams and coding agents describe each data product once, in
version-controlled files that follow open standards. A single command-line tool
(working name `dpspec`) scaffolds those files, lints them, finds breaking
changes, tests them, and translates them into the definitions a platform needs.
CI runs the same commands. This specification states what the tool and its
pipelines must do. How they do it is left to the plan.

This repository holds the tooling, not data products. Real products and their
contracts are defined in separate product repositories, which install the CLI
from this repository and run it through a reusable workflow that this
repository also provides. The products under `examples/` here are
fictional and exist only to test and document the tooling.

Terms used throughout:

- **Product**: one directory holding the specification of a data product.
- **Business document**: the product's ODPI ODPS 4.2 file, `product.odpi.yaml`.
- **Technical document**: the product's Bitol ODPS 1.1.0 file, `product.bitol.yaml`.
- **Contract**: an ODCS 3.2.0 file in `contracts/`.
- **Component**: a `DataComponent` extension document in `components/`, for a
  transformation, schedule, storage need, access policy, or observability need.
- **Binding**: a file in `bindings/` with the platform values for one target and
  environment.
- **Finding**: one problem reported by a command, with a rule ID.

## Decisions on the Intent's Open Questions

| # | Question | Decision for this spec |
| --- | --- | --- |
| 1 | Business document for every product? | Yes, required for every product. A policy rule can relax this for products marked internal. |
| 2 | First targets? | AWS lakehouse and dbt, as drafted. |
| 3 | Commit generated files? | Generated files are committed by default, so `translate --check` applies. A product can opt out and have CI build and publish them as artifacts instead. |
| 4 | Import existing definitions? | Not in the MVP. |
| 5 | Where does the reusable workflow live? | In this repository, as `.github/workflows/dpspec.yml`, next to the CLI it installs (FR-071, FR-074). Changed 2026-12-10; the earlier answer was `gh-aidlc-actions-workflows`. |
| 6 | Cross-repository contract resolution | This repository has no real contracts. Products live in separate product repositories and use the tooling from here, so a product that consumes another team's output port references a contract in another repository. The MVP resolves those references as pinned git references (FR-022). A registry or catalog can be added later without changing product documents. |
| 7 | Fine-grained access policy | The tooling for access policies comes from `authorization-sdlc-tools`. The policy definitions are stored in the product owner's repository, next to the product specifications this repository's tooling works on. Product specifications keep ODCS roles and classification and reference those policy projects (`authztools.yaml`), but never define fine-grained rules themselves (FR-008, FR-024, FR-025). |
| 8 | OpenLineage in the MVP? | Output only, and after the MVP. Comparing observed lineage with the specification is a later phase. |
| 9 | Which SLA and quality dimensions can be compared automatically? | The ones in [Layer mappings](#layer-mappings). Any other dimension produces an informational finding that asks for manual review. |

## User Scenarios and Testing

### User Story 1: Author and lint a product (Priority: P1)

A data product developer, human or agent, scaffolds a product, fills in its
documents, and runs lint locally. Lint reports every schema error, broken
reference, and policy violation, each with a rule ID, file, line, and suggested
fix, in a form an agent can act on without parsing prose.

**Why this priority**: every other capability needs specifications that are
known to be valid. On its own, this story already gives teams one verified
source of truth.

**Independent test**: run `init` and then `lint` on the result, then lint each
of the seven products under `examples/`. Then introduce one schema error, one
broken reference, and one policy violation, and confirm each is reported.

**Acceptance scenarios**:

1. **Given** an empty directory, **when** the developer runs `init` with a
   product name, **then** the tool writes a business document, a technical
   document, and one contract, all linked to each other and with no lint
   findings.
2. **Given** a contract with a field its schema does not allow, **when** lint
   runs, **then** a finding with rule ID, severity `error`, the file, and the
   line of the field is reported, and the exit code shows findings were found.
3. **Given** an output port whose `contractId` matches no contract, **when** lint
   runs, **then** a reference finding names the port and the missing ID.
4. **Given** `--format json`, **when** lint runs, **then** the output is a single
   JSON document listing every finding, in the same order on every run.
5. **Given** a finding suppressed without a reason, **when** lint runs, **then**
   the suppression is rejected and the original finding is still reported.

---

### User Story 2: Keep the business and technical layers consistent (Priority: P1)

A product owner edits the business document, and an engineer edits the
technical document and contracts. Lint shows where the two disagree, or where
the business document promises more than the contracts guarantee.

**Why this priority**: the two-layer model only works if drift between the
layers is caught. Acceptance criterion 4 of the intent depends on it.

**Independent test**: in an example product, change one shared value at a time
(name, version, status, an offered SLA, an exposed port), and confirm each
change produces exactly one layer finding.

**Acceptance scenarios**:

1. **Given** a business document whose access profile references a contract
   that no output port declares, **when** lint runs, **then** an error says the
   business document offers an undeclared output port.
2. **Given** a business document offering 99.9% uptime for a port whose contract
   states 99.5% availability, **when** lint runs, **then** an error says the
   offered SLA is stronger than the contract.
3. **Given** a business document with status `production` and a technical
   document with status `draft`, **when** lint runs, **then** an error cites
   the status mapping.
4. **Given** a business document that inlines a schema, **when** lint runs,
   **then** an error says schema belongs only in contracts.

---

### User Story 3: Detect breaking changes before merge (Priority: P2)

A reviewer sees, for each pull request, which contract changes are breaking,
which are compatible, which are business changes, and which downstream
products are affected.

**Why this priority**: it protects consumers once products are published, but
needs P1 first.

**Independent test**: run `diff` against a base ref after each kind of change in
FR-040, with and without a major version increment.

**Acceptance scenarios**:

1. **Given** a column removed from a contract behind a published output port
   and no major version increment, **when** `diff` runs, **then** it reports a
   breaking change and exits with findings.
2. **Given** the same change with the contract's major version incremented,
   **when** `diff` runs, **then** it reports the breaking change as accepted and
   exits without error findings.
3. **Given** a price change in the business document, **when** `diff` runs,
   **then** it is reported under business changes, separate from technical
   changes.
4. **Given** another product in the repository whose input port uses the changed
   contract, **when** `diff` runs, **then** that product is listed as affected.

---

### User Story 4: Translate a product for a platform (Priority: P2)

A platform engineer generates the definitions for a target from the neutral
specification and a binding, and sees exactly which features the target
translated, approximated, or could not express.

**Why this priority**: this is what removes the hand-maintained, per-platform
files, but it depends on a valid, resolved model.

**Independent test**: translate the acceptance-criterion product for both MVP
targets with only the binding changed, validate the output with each target's
own validator, and compare it with golden files.

**Acceptance scenarios**:

1. **Given** a valid product and an AWS lakehouse binding, **when** `translate`
   runs, **then** Iceberg table definitions and Lake Formation tag assignments
   compatible with `terraform-aws-lakehouse` are written, along with a coverage
   report.
2. **Given** the same product and a dbt binding, **when** `translate` runs,
   **then** dbt sources, model properties, contracts, and data tests are
   written and pass `dbt parse`.
3. **Given** the same inputs twice, **when** `translate` runs, **then** the output
   is byte-identical.
4. **Given** a column classification the target cannot enforce, **when**
   `translate` runs, **then** the command fails with a message naming the column
   and classification, and writes no files.
5. **Given** a committed generated file that was edited by hand, **when**
   `translate --check` runs, **then** it fails and names the file.

---

### User Story 5: Test specifications against data (Priority: P3)

A developer checks that sample data meets the contract on every pull request,
and an operator checks on demand that deployed data still does.

**Why this priority**: valuable, but lint and translation must be stable first,
and live tests need platform access.

**Independent test**: run fixture tests on a product with passing and failing
fixtures, then run a live test against a non-production target.

**Acceptance scenarios**:

1. **Given** fixtures that break a contract quality rule, **when** `test` runs at
   the fixture level, **then** the failing rule ID and contract are reported.
2. **Given** live-test credentials, **when** `test` runs at the live level,
   **then** it only reads data and reports each rule as passed, failed, or not
   run.

---

### User Story 6: Adopt the checks in a product repository (Priority: P3)

A team adds the reusable workflow from this repository to its
product repository by following only the documentation. The workflow runs the
CLI from this repository, and pull requests get findings as annotations.

**Why this priority**: this is how the tool reaches teams, and it depends on
every command above.

**Independent test**: a separate repository adopts the workflow from the
documentation alone (intent acceptance criterion 8).

**Acceptance scenarios**:

1. **Given** a repository with products, **when** it calls the reusable workflow
   with a few lines of YAML, **then** lint, diff, fixture tests, and
   `translate --check` run, and findings appear as pull request annotations on
   the right lines.
2. **Given** a pull request that changes one product, **when** the workflow
   runs, **then** only that product and those affected by it are tested.

---

### User Story 7: Add a translator without changing the core (Priority: P3)

A third party writes and releases a translator for a new target, and users
install it from an allow list.

**Independent test**: a sample third-party translator is installed, listed by
`targets`, and run, with no change to the core (intent acceptance criterion 7).

**Acceptance scenarios**:

1. **Given** an installed third-party translator on the allow list, **when**
   `targets` runs, **then** it is listed with its version and supported features.
2. **Given** a translator that is installed but not on the allow list, **when**
   any command runs, **then** it is not loaded and a warning names it.

### Edge Cases

- A product directory with a business document but no technical document, or
  the reverse.
- Two products declaring the same product ID, or two contracts with the same ID.
- A dependency cycle between products through input and output ports.
- A contract used by an input port of one product and the output port of
  another, where the producer is in a different product repository, and the
  pinned reference points at a tag that has been deleted.
- An access policy reference to an `authztools.yaml` that was moved or deleted
  in the product repository, or a policy that covers roles the contract does not
  declare.
- An ODPI field the official schema accepts but the specification does not
  define, such as a misspelled nested key. The official ODPI 4.2 schema allows
  unknown nested fields, so this needs a separate strict check (FR-016).
- Units that differ between layers, such as an uptime offered in percent and a
  frequency offered in hours against a contract in minutes.
- An SLA dimension that exists in only one layer, such as ODPI
  `emailResponseTime`.
- A binding missing a value the translator needs, or containing a literal
  secret.
- A product with no output ports, which is valid but cannot be offered in the
  business document.
- Older major versions of a contract that are mentioned in the business
  document but have no port.

## Requirements

### Specification model

- **FR-001**: Each product MUST be a directory containing `product.odpi.yaml`,
  `product.bitol.yaml`, and `contracts/*.odcs.yaml`, plus optional `components/`,
  `semantics/`, `bindings/`, and `tests/fixtures/`, as in the intent's layout.
- **FR-002**: Business, technical, and contract documents MUST validate against
  the official, unmodified JSON Schemas of ODPI ODPS 4.2, Bitol ODPS 1.1.0, and
  ODCS 3.2.0, vendored at those pinned versions.
- **FR-003**: The business and technical documents MUST be linked by ODPI
  `productID` equal to Bitol `id`. Each ODPI contract profile of type `ODCS`
  MUST have an `id` equal to an ODCS `id`, and each access profile MUST expose
  only contracts named by `contractId` on a Bitol output port.
- **FR-004**: Delivery components MUST be separate YAML documents of kind
  `DataComponent`, validated against a versioned JSON Schema published in this
  repository.
- **FR-005**: Components MUST be linked only from the technical layer, through
  `customProperties` or `authoritativeDefinitions` in Bitol ODPS or ODCS. A
  business document that references a component MUST produce a finding.
- **FR-006**: Components MUST describe needs, not platform mechanisms. The
  component schema MUST NOT include fields for platform-specific syntax such as
  cron expressions, DAG definitions, or account IDs.
- **FR-007**: The component schema MUST cover at least these component types:
  transformation (inputs, outputs, engine type, code location), schedule
  (trigger, dependencies, retries, freshness target), storage (table format,
  zone, partitioning, retention, sizing class), access policy, and
  observability (signals, alert thresholds).
- **FR-008**: Roles and classification MUST be expressed with ODCS roles and
  classification. The access policy component MUST state sensitivity,
  regulation, and permitted purpose, and MUST reference fine-grained access
  policy definitions by the path of their `authztools.yaml` configuration in
  the same product repository. Those definitions use the format and tooling of
  `authorization-sdlc-tools` (`authztools`). Row
  filters, column masks, and similar rules MUST NOT be expressible in a
  component.
- **FR-009**: Bindings MUST hold all platform values (account IDs, regions,
  catalog names, servers, engine tuning) for one target and environment, and
  MUST hold only references to secrets, never their values.
- **FR-010**: Apache Ossie semantic documents MUST be ignored unless an
  experimental flag is set, and no other feature may depend on them.

### Layer mappings

- **FR-011**: Lifecycle status MUST map from ODPI to Bitol ODPS (and to each
  contract the product owns) as follows, and lint MUST cite this table:

  | ODPI ODPS status | Bitol ODPS and ODCS status |
  | --- | --- |
  | `announcement`, `draft` | `proposed` |
  | `development`, `testing`, `acceptance` | `draft` |
  | `production` | `active` |
  | `sunset` | `deprecated` |
  | `retired` | `retired` |

- **FR-012**: Offered SLAs MUST be compared with contract SLA properties using
  this mapping, after converting units. For each offered dimension, the contract
  value MUST be at least as strong: greater than or equal for `availability`,
  less than or equal for the others.

  | ODPI SLA dimension | ODCS SLA property |
  | --- | --- |
  | `uptime` | `availability` |
  | `updateFrequency` | `frequency` |
  | `responseTime` | `responseTime` (custom property) |
  | `timeToDetect`, `timeToNotify`, `timeToRepair` | Same name |

  ODPI dimensions with no contract counterpart, such as `emailResponseTime`,
  are support commitments and MUST NOT be compared.
- **FR-013**: Each data quality dimension offered in the business document MUST
  be backed by at least one ODCS quality rule with the same dimension, where
  ODPI `validity` maps to ODCS `conformity` and all other names map to
  themselves.
- **FR-014**: The profile named `default` covers every contract exposed through
  an access profile. Another profile covers the contracts of the access
  profiles it is bound to, wherever the business document places an `SLA` or
  `dataQuality` reference next to an `access` reference, such as in a pricing
  plan offering. A contract is relevant to an offered SLA dimension when it
  states the mapped SLA property, and at least one covered contract MUST state
  it. A value that applies to the whole contract MUST meet the offer. Values
  scoped to an output port (an `outputPort` custom property) MUST all meet a
  `default` offer, and at least one MUST meet the offer of a bound profile,
  because the business document does not name the port behind an access
  profile.
- **FR-015**: Name and product version MUST match between layers, and the
  business document MUST NOT contain schema, endpoints, servers, or
  authentication details.

### Lint

- **FR-016**: Lint MUST validate each document against its pinned official
  schema and, separately, against a strict profile that rejects fields the
  standard does not define. Strict-profile findings MUST have their own rule
  IDs, so they can be told apart from official schema failures.
- **FR-017**: Lint MUST resolve every contract, component, port, and code path
  reference and report a cycle in the product dependency graph.
- **FR-018**: Lint MUST apply the ownership rules in the intent and the mappings
  in FR-011 to FR-015.
- **FR-019**: Lint MUST support configurable policy rules, with built-in rules
  for an owner on each product, a contract on each output port, and a
  classification on each column.
- **FR-020**: Lint MUST report platform-specific values found outside a binding,
  such as account IDs, ARNs, region codes, and engine hostnames.
- **FR-021**: Lint MUST work offline and need no cloud credentials.
- **FR-022**: Lint MUST resolve contract references to other product
  repositories given as git references pinned to a tag or commit, and MUST
  report an unpinned reference (a branch name) or any other external
  reference as an error. Resolution MUST be able to use a local cache, so lint
  stays offline once references have been fetched.
- **FR-023**: A finding MUST be suppressible only with a recorded reason, in the
  repository, and the suppression MUST be listed in JSON output.
- **FR-024**: Lint MUST check that each access policy reference resolves to a
  valid `authztools.yaml` in the same repository. Where an `authztools` report
  is available, lint MUST also check that every ODCS role in the contract is a
  principal of the policy's Lake Formation target with the role's access level
  on the contract's tables, and MUST report principals with access to those
  tables that are not contract roles.
- **FR-025**: Lint MUST NOT validate the contents of policy definitions itself.
  Where `authztools` is installed, lint MUST call it (`authztools report`), or
  read a report bundle it already produced, and report its findings and failed
  verdict as findings with their own rule IDs. Where it is not installed, lint
  MUST report that the policies were not validated.

### Command-line interface

- **FR-030**: One CLI MUST provide the commands `init`, `lint`, `diff`, `test`,
  `translate`, and `targets`. CI MUST call the CLI and MUST NOT reimplement its
  checks.
- **FR-031**: Every command MUST support `--format json`, and JSON output MUST
  conform to a published, versioned output schema.
- **FR-032**: Exit codes MUST distinguish success with no findings (`0`),
  findings at or above the failure threshold (`1`), and tool or usage failure
  (`2`).
- **FR-033**: Each finding MUST have a stable rule ID, severity (`error`,
  `warning`, or `info`), file, line, column where known, message, and suggested
  fix where one exists.
- **FR-034**: For the same input and tool version, output MUST be identical,
  including the order of findings.
- **FR-035**: `init` MUST scaffold a product whose documents pass lint with no
  findings.

### Compatibility (`diff`)

- **FR-040**: `diff` MUST compare against a given git base ref and classify as
  breaking: removing or renaming a column, narrowing a type, making an optional
  column required, removing an allowed value, and weakening any SLA on a
  published output port. All other contract changes MUST be classified as
  compatible.
- **FR-041**: A breaking change MUST be an error unless the contract's major
  version is incremented in the same change.
- **FR-042**: Changes to pricing, licensing, or the offered SLA MUST be reported
  in a separate business-change section.
- **FR-043**: `diff` MUST list the products in the same repository that
  consume each changed contract, and MUST state that consumers in other
  repositories were not checked. Finding consumers across repositories waits
  for a registry or catalog.
- **FR-044**: An output port counts as published when its product's ODPI status
  is `production` or `sunset`.

### Test

- **FR-050**: `test` MUST support fixture, translation, and live levels as in
  the intent.
- **FR-051**: Fixture tests MUST run ODCS quality rules on sample data with a
  local engine and need no cloud credentials.
- **FR-052**: Translation tests MUST compare output with golden files and run
  the target's own validator.
- **FR-053**: Live tests MUST be read-only, use short-lived credentials, and
  report each rule as passed, failed, or not run.

### Translate

- **FR-060**: A translator MUST be a plugin with a declared interface. It takes a
  validated, resolved model and a binding, and returns files and a coverage
  report.
- **FR-061**: Translators MUST be versioned and released independently of the
  core, and loaded only from an explicit allow list.
- **FR-062**: Output MUST be byte-identical for the same specification, binding,
  and translator version.
- **FR-063**: Where the output format allows comments, each generated file MUST
  have a header naming the source specification, its version, and the
  translator version.
- **FR-064**: The coverage report MUST mark each specified feature `translated`,
  `approximated`, or `unsupported`.
- **FR-065**: An `unsupported` access, classification, or retention feature MUST
  fail the command, write no output, and not be downgradable to a warning.
- **FR-066**: Missing classification or access metadata MUST never produce
  broader access in generated output than the most restrictive applicable
  setting.
- **FR-067**: `translate --check` MUST fail when committed output differs from
  what the specification would generate, naming each differing file.
- **FR-068**: `targets` MUST list each installed translator with its version and
  the features it supports.
- **FR-069**: The MVP MUST include an AWS lakehouse translator (Iceberg table
  definitions and Lake Formation tag assignments compatible with
  `terraform-aws-lakehouse`) and a dbt translator (sources, model properties,
  contracts, and data tests).

### CI

- **FR-070**: This repository's CI MUST lint and unit-test the CLI, validate the
  extension schemas, and run every product under `examples/` through lint and
  every MVP translator.
- **FR-071**: A reusable GitHub Actions workflow in this repository
  MUST install a pinned release of the CLI from this repository, run `lint`,
  `diff`, fixture tests, and `translate --check`, and add findings as pull
  request annotations. The workflow MUST NOT contain its own checks.
- **FR-072**: The workflow MUST run cheap checks first and test only changed
  products and the products affected by them.
- **FR-073**: The CLI MUST NOT depend on GitHub, so other CI systems can run the
  same checks.
- **FR-074**: This repository MUST publish versioned CLI releases that the
  workflow can install by exact version, and document the commands, flags,
  JSON output schema, and exit codes the workflow relies on. A change to any
  of these MUST be released as a new major version.

### Key Entities

- **Product**: a directory and its documents. Identified by product ID.
- **Contract**: an ODCS document. Identified by ID and version, and used by
  ports.
- **Port**: an input, output, or management port in the technical document.
- **Component**: a `DataComponent` document linked from the technical layer.
- **Binding**: platform values for one target and environment.
- **Finding**: rule ID, severity, location, message, suggested fix, and
  suppression status.
- **Coverage report**: one entry per specified feature, with its translation
  status and a reason.
- **Translator**: a plugin with a name, a version, and its supported features.

## Non-Functional Requirements

- **NFR-001 Security**: lint, diff, fixture tests, and translation need no cloud
  credentials. Live tests in CI use OIDC. Specifications, fixtures, and
  bindings contain no secrets or real personal data.
- **NFR-002 Fail closed**: see FR-065 and FR-066.
- **NFR-003 Performance**: `lint` on a repository with 100 products finishes in
  under 30 seconds on a standard GitHub-hosted runner.
- **NFR-004 Supply chain**: dependencies and actions are pinned to exact
  versions or commit SHAs, and translators come only from the allow list.
- **NFR-005 Documentation**: every lint rule, extension field, and translator
  has a reference page generated from its source.
- **NFR-006 Upgrades**: changing a pinned standard version is an explicit,
  reviewed change that updates the vendored schemas and the strict profile
  together.

## Success Criteria

- **SC-001**: All seven products under `examples/` pass lint with no error
  findings.
- **SC-002**: A product with at least one input port, two output ports, a
  transformation, a schedule, and an access policy passes the official JSON
  Schemas unmodified, and translates to valid AWS lakehouse and dbt definitions
  with only the binding changed (intent acceptance criteria 1 and 2).
- **SC-003**: Each of these faults fails CI with a finding naming the file,
  line, and rule: an invalid schema, a broken reference, an unversioned
  breaking change, an undeclared offered port, and an SLA stronger than its
  contract (intent acceptance criteria 3 and 4).
- **SC-004**: A hand edit to a generated file fails `translate --check` (intent
  acceptance criterion 5).
- **SC-005**: Translating a classification the target cannot enforce fails with
  a clear message and writes no files (intent acceptance criterion 6).
- **SC-006**: A sample third-party translator runs without any change to the
  core (intent acceptance criterion 7).
- **SC-007**: A separate repository adopts the reusable workflow using only its
  documentation (intent acceptance criterion 8).
- **SC-008**: Running any command twice on the same input gives identical
  output.
- **SC-009**: `lint` on 100 products finishes in under 30 seconds on a standard
  GitHub-hosted runner.
- **SC-010**: Each deliberate fault in a mutation suite (one fault per lint rule
  family) is caught by exactly the intended rule.

## Assumptions

- Python is the implementation language, and `datacontract-cli` is evaluated
  for contract-level lint, tests, and exports before new code is written.
- The ODPI license text uses the `license.en` form from the ODPI 4.2 prose, even
  though the official schema does not check it.
- Endpoints and authentication are added from bindings when a business document
  is published, and are never written by hand.
- One product per directory, and every product in a repository is linted on
  each run, even when only some are tested.
- `examples/` is the reference set of products for CI and documentation. The
  products are fictional, and no real product or contract is defined in this
  repository.
- Product repositories can read each other's repositories at pinned versions
  in CI.
- `authorization-sdlc-tools` is released as the `authztools` CLI
  (`authz-aidlc-tools` 0.1.1, 2026-12-24). It does not declare covered roles;
  they are derived from the `effective_access` section of its audit report
  (research R4). Validation needs its pinned toolchain (`cedar`, `cvc5`).

## Out of Scope

- Creating a new product or contract standard.
- Running pipelines, storing data, serving queries, or deploying to a platform.
- Replacing a data catalog or marketplace.
- Generating business logic. Transformation code is referenced, not expressed.
- Two-way sync from generated files back to specifications.
- Importing existing dbt projects or Glue or Iceberg tables.
- Orchestrator, Snowflake, Databricks, OpenLineage, catalog, and semantic-layer
  translators (later phases).
- Portfolio-level ODPI specifications (ODPC, ODPG, ODPV).
- The format, validation, and translation of fine-grained access policies such
  as row filters and column masks, which belong to `authorization-sdlc-tools`.
- A contract registry or catalog, and finding consumers across repositories.

## Dependencies

- ODPI ODPS 4.2, Bitol ODPS 1.1.0, and ODCS 3.2.0 JSON Schemas.
- `terraform-aws-lakehouse` for the AWS lakehouse target's expected inputs.
- dbt, for `dbt parse` in translation tests.
- `datacontract-cli`, if the evaluation adopts it.
- GitHub Actions, which runs the reusable workflow.
- `authorization-sdlc-tools` (`authztools`), the tooling for fine-grained access
  policies, which also owns Lake Formation LF-Tags, tag assignments, and grants.
- Product repositories, which hold the real products, contracts, and access
  policy definitions.
