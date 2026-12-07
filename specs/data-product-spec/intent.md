# Intent: Data Product Specification and Translation

Status: draft, 2026-12-07

## Summary

Define every data product, and every component used to deliver it, as
version-controlled specifications in a vendor-neutral standard. Provide CI
pipelines that lint and test those specifications, and tooling that translates
them into the configuration or definitions a particular platform or runtime
needs. Humans and coding agents edit one neutral definition, and
platform-specific files are generated from it.

## Background

- A data product is usually defined in many places at once: table DDL,
  transformation code, orchestration config, access policies, quality checks,
  semantic models, and catalog entries. These drift apart, and each is tied to
  one vendor.
- Coding agents need a definition that is complete, machine-readable, and
  cheap to verify. Platform config scattered across tools is none of these.
- Open standards now cover much of the problem: data products, data contracts,
  and lineage each have at least one published standard with a schema. See
  [Standards](#standards).
- They do not cover everything needed to *deliver* a product. None of them is
  designed to describe a full set of pipelines, schedules, and deployable
  resources. Bitol's Open Orchestration & Control Standard (OOCS) is only a
  proposal.

## Goals

1. **One source of truth**: a data product and all its components are fully
   described by specification files in git.
2. **Neutral by default**: use published open standards where they exist, and
   a small documented extension only where they don't.
3. **Verified in CI**: every change is linted, checked for compatibility, and
   tested before merge, with the same commands available locally.
4. **Translatable**: generate platform and runtime definitions through
   pluggable translators, so adding a platform doesn't change the specs.
5. **Nothing lost silently**: a translator reports every part of a
   specification its target cannot express.
6. **Agent-native**: structured output, stable rule IDs, and deterministic
   results that agents can act on without parsing prose.

## Non-Goals

- Creating a new data product or data contract standard.
- Executing pipelines, storing data, or serving queries.
- Deploying to a platform. Translators write files, and existing deployment
  tools (Terraform, dbt, and others) apply them.
- Replacing a data catalog or marketplace. Specifications can be published to
  one.
- Generating complex business logic. Transformation code is referenced by the
  specification, not expressed in it.
- Two-way sync. Edits to generated files are not merged back into specs.

## Standards

Open Data Product Initiative (ODPI) specifications define the business-facing
product. Bitol standards define its technical implementation.

| Layer | Standard | Version | Used for |
| --- | --- | --- | --- |
| Business | [Open Data Product Specification](https://opendataproducts.org) (ODPI ODPS) | 4.2 | Value proposition, use cases, strategy and KPIs, pricing, licensing, and the service offered to consumers |
| Technical | [Open Data Product Standard](https://github.com/bitol-io/open-data-product-standard) (Bitol ODPS) | 1.1.0 | Input, output, and management ports, and the team that runs the product |
| Technical | [Open Data Contract Standard](https://github.com/bitol-io/open-data-contract-standard) (ODCS) | 3.2.0 | Schema, quality rules, measurable SLAs, roles, servers |
| Lineage | [OpenLineage](https://openlineage.io) | 1.55.0 | Candidate for lineage output and runtime lineage checks |
| Semantic | [Apache Ossie](https://ossie.apache.org) (incubating, formerly OSI) | No official release | Experimental, for metrics, dimensions, and relationships |

Both product standards use the acronym ODPS, so this document always qualifies
it. ODPI also publishes specifications for catalogs (ODPC), graphs (ODPG), and
vocabulary (ODPV). They are the first candidates if portfolio-level definitions
are needed, but are not in the MVP.

### Linking the business and technical layers

Each product has one ODPI ODPS document and one Bitol ODPS document, joined by
identifiers the standards already have:

| Link | ODPI ODPS | Bitol side |
| --- | --- | --- |
| Product | `productID` | Bitol ODPS `id` |
| Contract | `id` of a contract profile with type `ODCS` | ODCS `id`, also named by `contractId` on the port |
| Access to a port | Access profile that references the contract profile | Output port with the same `contractId` |

Input ports, transformations, and internal contracts appear only in the
technical layer.

### Ownership of overlapping content

The standards overlap, so each fact has one authoritative document. Where
another document also needs it, lint checks that the two agree.

| Content | Authoritative | Rule for the other layer |
| --- | --- | --- |
| Name, description, value, use cases | ODPI ODPS | Bitol ODPS name must match; its description covers technical usage and limits |
| Pricing, licensing, KPIs, visibility | ODPI ODPS | Not repeated |
| Lifecycle status | ODPI ODPS | Bitol ODPS status must match through a documented mapping, because the suggested values differ |
| Product version | Bitol ODPS | ODPI ODPS `productVersion` must match |
| Ports and dependencies | Bitol ODPS | ODPI ODPS access profiles may expose only declared output ports |
| Schema and classification | ODCS | Referenced, never inlined in ODPI ODPS |
| SLA and quality | ODCS for what is measured and tested | ODPI ODPS states what is offered to consumers, and must not promise more than the contract |
| Endpoints and authentication | Platform binding | Added to published ODPI ODPS output, not written by hand |

### Role of OpenLineage

OpenLineage is an event model for lineage metadata, not a format for authoring
products, so it complements the other standards:

- **Design time**: its `JobEvent` and `DatasetEvent` types describe jobs and
  datasets without a run. A translator can emit them from the specified
  inputs, transformations, and outputs.
- **Run time**: integrations for Airflow, dbt, Spark, Flink, and others emit
  run events. Comparing those with the specification shows undeclared inputs
  or outputs.

Specifications remain the source of truth, and lineage events are never edited
by hand.

## Specification Model

### What is specified

| Component | Describes | Proposed standard |
| --- | --- | --- |
| Business product | Purpose, value, use cases, KPIs, pricing, licensing, lifecycle status | ODPI ODPS |
| Technical product | Domain, team, version, ports, dependencies | Bitol ODPS |
| Data contract | Schema, semantics, classification, SLAs, terms | ODCS |
| Quality rules | Checks on data behind a port | ODCS `quality` |
| Transformation | Inputs, outputs, engine type, code location | Extension |
| Orchestration | Triggers, dependencies, retries, freshness targets | Extension; revisit when OOCS matures |
| Storage and compute needs | Table format, zone, partitioning, retention, sizing class | ODCS where it has a field, otherwise extension |
| Access policy | Roles, sensitivity, regulation, permitted purpose | ODCS roles and classification, plus extension |
| Semantic model | Metrics, dimensions, relationships | Apache Ossie, behind an experimental flag |
| API or event interface | Non-tabular output ports | OpenAPI and AsyncAPI, referenced from the port |
| Lineage | Declared and observed dependencies between datasets and jobs | Derived from ports and transformations, emitted as OpenLineage |
| Observability | Signals, alert thresholds, result endpoints | Bitol ODPS management ports and ODCS SLAs, plus extension |

Ossie has no official Apache release yet, so its schema may change and nothing
else may depend on it.

### Extension for delivery components

- A delivery component is a separate YAML document of kind `DataComponent`,
  with its own versioned JSON Schema in this repository.
- Product and contract documents stay valid against their official schemas.
- Only the technical layer links to components, through the `customProperties`
  and `authoritativeDefinitions` extension points of Bitol ODPS and ODCS. The
  business layer has no knowledge of them.
- Components describe **what is needed** ("daily by 06:00 UTC, retry 3
  times"), not how a platform does it (an Airflow DAG or a cron expression in
  Step Functions).
- When an open standard matures to cover a component type, the extension for
  that type is deprecated and a migration is provided.

### Platform bindings

Account IDs, regions, catalog names, and engine tuning go in a binding file
for each target and environment, separate from the neutral specification.
Where ODCS puts platform detail in the contract itself, such as `servers`, the
translator supplies it from the binding. Bindings never contain secrets, only
references to them.

### Proposed layout in a product repository

```text
data-products/
  customer-orders/
    product.odpi.yaml          # business-facing product (ODPI ODPS)
    product.bitol.yaml         # technical product (Bitol ODPS)
    contracts/
      orders.odcs.yaml
    components/
      orders-transform.component.yaml
      orders-schedule.component.yaml
    semantics/
      orders.semantic.yaml
    bindings/
      aws-lakehouse.dev.yaml
      aws-lakehouse.prod.yaml
    tests/
      fixtures/
```

## Functional Requirements

### CLI

One CLI (working name `dpspec`) is the only implementation of every check, and
CI calls it rather than duplicating logic.

| Command | Purpose |
| --- | --- |
| `init` | Scaffold a product with valid minimal specifications |
| `lint` | Validate schemas, references, and policy rules; offline |
| `diff` | Classify changes against a base git ref as breaking or compatible |
| `test` | Run specification tests against fixtures or a live target |
| `translate` | Generate definitions for a target from specs and a binding |
| `targets` | List translators and the specification features each supports |

Every command supports `--format json`. Exit codes distinguish findings from
tool failures.

### Lint

1. **Schema**: each document is valid against the pinned version of its
   standard's JSON Schema.
2. **References**: every contract, component, port, and code path resolves,
   and the dependency graph has no cycles.
3. **Layer consistency**: the business and technical documents are linked and
   follow the [ownership rules](#ownership-of-overlapping-content).
4. **Policy**: configurable organization rules, for example that each product
   has an owner, each output port has a contract, and each column has a
   classification.
5. **Neutrality**: platform-specific values outside a binding are reported.

Each finding has a rule ID, severity, file, line, and suggested fix. A rule can
be suppressed only with a recorded reason.

### Compatibility

1. Removing or renaming a column, narrowing a type, or weakening an SLA on a
   published output port is a breaking change.
2. A breaking change fails CI unless the contract's major version is
   incremented.
3. Changes to pricing, licensing, or the offered SLA are reported separately as
   business changes, so they can be sent to different reviewers.
4. The report lists the downstream products in the repository that use the
   changed contract.

### Test

| Level | Needs | Runs |
| --- | --- | --- |
| Fixture | Sample data in the repository and a local engine | Every pull request |
| Translation | Golden files and the target's own validator, such as `terraform validate` or `dbt parse` | Every pull request |
| Live | Credentials for a non-production platform | On demand or on a schedule |

Live tests check that deployed data meets its contract. They are read-only.
Where a platform emits OpenLineage events, a later phase can also check that
observed lineage matches the declared inputs and outputs.

### Translate

1. A translator is a plugin with a declared interface. It receives a validated,
   resolved model and a binding, and returns files plus a coverage report.
2. Output is deterministic: the same specs, binding, and translator version
   give byte-identical files.
3. Generated files carry a header, where the format allows comments, with the
   source specification, its version, and the translator version.
4. The coverage report marks each specified feature as `translated`,
   `approximated`, or `unsupported`. Unsupported access, classification, or
   retention features fail the command and cannot be downgraded to warnings.
5. `translate --check` fails if committed output differs from what the specs
   would generate.
6. Translators can be released and versioned independently of the core.

### Initial targets

The first two targets are deliberately different in kind, to prove the
interface isn't shaped around one platform.

| Target | Generates | Phase |
| --- | --- | --- |
| AWS lakehouse | Iceberg table definitions and Lake Formation tag assignments compatible with `terraform-aws-lakehouse` | MVP |
| dbt | Sources, model properties, contracts, and data tests | MVP |
| Orchestrator (Airflow, Dagster, or Step Functions) | Schedules and dependencies | Later |
| Snowflake, Databricks | Tables, grants, and tags | Later |
| OpenLineage | Design-time job and dataset events for any compatible backend | Later |
| Marketplace or data catalog | Published ODPI ODPS document with endpoints from the binding, and catalog entries | Later |
| Semantic layer | Metrics, dimensions, and relationships | Later |

### CI pipelines

1. **This repository**: lint and unit-test the CLI, validate extension schemas,
   and run all example products through every MVP translator.
2. **Product repositories**: a reusable GitHub Actions workflow runs `lint`,
   `diff`, fixture tests, and `translate --check`, and adds findings as pull
   request annotations. Callers need only a few lines of YAML.
3. Cheap checks run first, and only products affected by a change are tested.
4. The CLI does not depend on GitHub, so other CI systems can run the same
   checks.

## Design Considerations

- **Reuse before building**: `datacontract-cli` already lints ODCS, tests
  contracts against live data, and exports to many formats, including dbt and
  SQL DDL. Evaluate wrapping it for contract-level work, and focus new code on
  products, components, bindings, compatibility, and coverage reports.
- **Language**: Python is proposed, matching the repository's `.gitignore` and
  the `datacontract-cli` ecosystem.
- **Standard upgrades**: official schemas are vendored at pinned versions, so
  lint works offline and upgrades are explicit, reviewed changes.

## Non-Functional Requirements

- **Security**: lint, diff, fixture tests, and translation need no cloud
  credentials. Live tests use short-lived credentials (OIDC in CI).
  Specifications and fixtures contain no secrets or real personal data.
- **Fail closed**: missing classification or access metadata never results in
  broader access in generated output.
- **Performance**: `lint` on a repository with 100 products finishes in under
  30 seconds on a standard GitHub-hosted runner.
- **Supply chain**: dependencies and actions are pinned, and translator plugins
  are installed only from an explicit list.
- **Documentation**: every lint rule, extension field, and translator has a
  reference page generated from its source.

## Acceptance Criteria

1. An example product with at least one input port, two output ports, a
   transformation, a schedule, and an access policy is fully specified, and its
   ODPI ODPS, Bitol ODPS, and ODCS files pass the official JSON Schemas
   unmodified.
2. The same specification generates valid AWS lakehouse and dbt definitions,
   with only the binding differing between them.
3. A pull request with an invalid schema, a broken reference, or an unversioned
   breaking change fails CI with a finding that names the file, line, and rule.
4. A business document that offers an undeclared output port, or a stronger SLA
   than its contract, fails lint.
5. A hand edit to a generated file fails `translate --check`.
6. Translating a classification the target cannot enforce fails with a clear
   message and writes no output.
7. A sample third-party translator can be added without changing the core.
8. A separate repository adopts the reusable workflow using only its
   documentation.

## Open Questions

1. Is a business document required for every product, or only for products
   offered outside the owning team? This draft requires it for every product.
2. Are the AWS lakehouse and dbt the right first targets?
3. Should generated files be committed for review, or built in CI and published
   as artifacts? `translate --check` applies only if they are committed.
4. Should the tooling import existing definitions (dbt projects, Glue or
   Iceberg tables) to help adoption? Not in the MVP as drafted.
5. Should the reusable workflow live here or in `gh-aidlc-actions-workflows`
   with the other shared workflows?
6. How are contracts resolved across repositories: git references, a registry,
   or a catalog?
7. Should fine-grained access policy be defined here, or referenced from
   `authorization-sdlc-tools`?
8. Is OpenLineage only an output, or should the MVP also compare observed
   lineage with the specification?
9. Which SLA and quality dimensions can be compared automatically between ODPI
   ODPS and ODCS? Those without a clear mapping need manual review.
