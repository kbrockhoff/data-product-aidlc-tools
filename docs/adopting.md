# Adopting dpspec in a product repository

This guide is for teams who keep data products in their own repository. It
covers installing the `dpspec` CLI, running its checks in CI with the
reusable workflow from this repository, and deploying what it generates. This
repository holds only the tooling and fictional examples.

Reference pages, generated from the code:

- [Command-line reference](reference/cli.md): commands, flags, and exit codes
- [Rule reference](reference/rules.md): every rule ID and its default severity
- [Extension reference](reference/extensions.md): components and bindings
- [Translator reference](reference/translators.md): features and binding settings
- [JSON output schema](../packages/dpspec/src/dpspec/schemas/output/v1.json)

## Repository layout

Each product is a directory with a business document, a technical document,
and its contracts. Delivery components, platform bindings, access policies,
and fixtures sit next to them:

```text
dpspec.yaml                         # optional configuration, at the repository root
customer-360/
  product.odpi.yaml                 # business layer: ODPI ODPS 4.2
  product.bitol.yaml                # technical layer: Bitol ODPS 1.1.0
  contracts/customer-360.odcs.yaml  # ODCS 3.2.0
  components/*.component.yaml       # transformation, schedule, storage, access, observability
  bindings/<target>.<env>.yaml      # platform values: accounts, regions, tenants
  policies/*.policy.yaml            # access policies, from authorization-sdlc-tools
  tests/fixtures/<contract>/<object>.csv
  generated/<target>/<env>/         # translator output, committed
```

Run `dpspec init "Customer 360"` to start a product that already lints clean.
[`examples/master-data`](../examples/master-data) is a complete product with
components, bindings, fixtures, and generated output.

Platform values belong only in `bindings/`. Secrets never appear anywhere;
bindings hold references to them under `secretRefs` (`env:`, `aws-ssm:`,
`vault:`, `op://`, and so on).

## Install a pinned release

Releases are GitHub Releases of this repository, one tag per package:
`dpspec-v<version>`, `dpspec-aws-lakehouse-v<version>`, and
`dpspec-dbt-v<version>`. They are not on PyPI. Install every dpspec package
by URL in one command, so no dpspec package can be resolved from an index:

```bash
REPO=https://github.com/kbrockhoff/data-product-aidlc-tools/releases/download
uv tool install \
  "dpspec[test] @ $REPO/dpspec-v0.1.0/dpspec-0.1.0-py3-none-any.whl" \
  --with "dpspec-aws-lakehouse @ $REPO/dpspec-aws-lakehouse-v0.1.0/dpspec_aws_lakehouse-0.1.0-py3-none-any.whl" \
  --with "dpspec-dbt @ $REPO/dpspec-dbt-v0.1.0/dpspec_dbt-0.1.0-py3-none-any.whl"
dpspec --version
```

The `test` extra adds datacontract-cli for fixture tests; leave it out when
you do not run them. Each release has a `SHA256SUMS` file and a build
provenance attestation. Verify a downloaded wheel with:

```bash
gh attestation verify dpspec-0.1.0-py3-none-any.whl --repo kbrockhoff/data-product-aidlc-tools
```

A change to a command, flag, the JSON output, an exit code, or a rule ID is
released as a new major version, so pin exact versions and upgrade on
purpose.

## Check pull requests with the reusable workflow

Add `.github/workflows/dpspec.yml` to the product repository:

```yaml
name: dpspec

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  dpspec:
    permissions:
      contents: read
      attestations: read # to verify the release wheels
    # Pin the workflow to a commit of this repository, not a branch or tag.
    uses: kbrockhoff/data-product-aidlc-tools/.github/workflows/dpspec.yml@<commit sha>
    with:
      dpspec-version: 0.1.0
      aws-lakehouse-version: 0.1.0 # leave out the targets you do not use
      dbt-version: 0.1.0
```

The workflow downloads the release wheels, checks them against the release's
`SHA256SUMS` and build provenance attestations, installs them, and runs:

1. `dpspec lint`. The other checks run only when lint passes.
2. `dpspec diff` against the pull request's base branch.
3. `dpspec test --level fixture`.
4. `dpspec translate --check`.

Findings appear as annotations on the pull request, and the job fails when any
check has findings at or above `failOn`. The workflow contains no checks of
its own: everything it reports comes from the CLI, so running the same
commands locally gives the same results.

On pull requests, fixture tests and `translate --check` cover only the
products that changed and the products that consume them
(`--affected-since`); on pushes they cover every product. A change to
`dpspec.yaml` affects every product.

| Input | Default | Description |
| --- | --- | --- |
| `dpspec-version` | | Exact dpspec release. Required. |
| `aws-lakehouse-version`, `dbt-version` | | Exact translator releases; empty skips the translator. |
| `extra-packages` | | More translators, one pip requirement per line. `dpspec.yaml` must allow them. |
| `working-directory` | `.` | Directory with the products and `dpspec.yaml`. |
| `base-ref` | pull request base | Ref for `diff` and affected products. |
| `affected-only` | `true` | Test only changed and consuming products. |
| `fixture-tests` | `true` | Run fixture tests. |
| `translate-check` | `true` | Check committed translator output. |
| `fetch-contracts` | `false` | Fetch contracts from other repositories, cached between runs. |
| `python-version` | `3.12` | Python for the CLI. |

## Run the checks locally or in another CI system

The CLI does not depend on GitHub, so other CI systems can run the same
commands. Run the cheap checks first. All of them work offline except
`lint --fetch`:

```bash
dpspec lint . --format github                         # schemas, references, layers, policy
dpspec diff . --base origin/main --format github      # breaking contract changes
dpspec test . --level fixture --format github         # quality rules on fixtures
dpspec translate . --check --format github            # committed output is current
```

Add `--affected-since origin/main` to `test` and `translate` to limit them to
changed and consuming products.

| Exit code | Meaning |
| --- | --- |
| 0 | No findings at or above the failure threshold |
| 1 | Findings at or above the threshold |
| 2 | Tool or usage error |

`--format github` prints workflow commands that GitHub shows as annotations on
the changed lines. `--format json` prints one document per run that follows
the output schema; use it when a tool or an agent reads the results.

`diff` needs the base commit, so check out with enough history, for example
`actions/checkout` with `fetch-depth: 0`.

## Configure

`dpspec.yaml` at the repository root is optional:

```yaml
version: 1
failOn: error            # lowest severity that fails a command: error, warning, or info
rules:
  ACC100: off            # policies are not validated until authorization-sdlc-tools exists
  POL003: warning        # change a rule's severity
suppressions:
  - rule: LAY005
    path: customer-360/product.odpi.yaml
    pointer: /product/SLA       # optional
    reason: Offer agreed with consumers before the contract catches up.
translators:
  allow: [aws-lakehouse, dbt, data-dictionary]
```

Every suppression needs a reason. `TRN001`, a feature the target cannot
enforce, can be neither turned off nor suppressed.

Without `translators.allow`, only the first-party translators are loaded, and
only from their own packages. Any other translator must be installed and
listed; a translator that is not allowed is never imported.

## Contracts from other repositories

An input port that consumes another team's output port names the contract
and pins where to read it, with a tag or a full commit, never a branch:

```yaml
inputPorts:
  - name: customers
    version: 3.0.0
    contractId: 5b0c6c1e-7c0b-4a39-9a55-0d6f0f6b1a02
    customProperties:
      - property: dpspecContractSource
        value: git+https://github.com/example/customer-360@v3.0.0#contracts/customer-360.odcs.yaml
```

`dpspec lint --fetch` fetches pinned sources into a cache
(`DPSPEC_CACHE_DIR`, or `$XDG_CACHE_HOME/dpspec`, or `~/.cache/dpspec`).
Later runs, including the other commands, read the cache and work offline.
Cache the directory between CI runs.

## Access policies

Fine-grained access policies, such as row filters, are written with
`authorization-sdlc-tools` and stored in the product's `policies/` directory.
An access policy component references them. Until `authorization-sdlc-tools`
is available, lint checks only that each referenced file exists (`ACC001`)
and warns that the policies were not validated (`ACC100`). Translators record
classification and regulations, and report fine-grained policies as not
translated (`TRN002`).

## Translate

`dpspec translate` writes `<product>/generated/<target>/<env>/` for every
binding whose target has an allowed translator. Commit the output and let
`translate --check` keep it current; never edit it by hand. Each directory
has a `dpspec-coverage.json` that marks every feature translated,
approximated, or unsupported.

### AWS lakehouse

The output is a Terraform module that reads two outputs of
`terraform-aws-lakehouse`:

```hcl
module "customer_360_tables" {
  source            = "./customer-360/generated/aws-lakehouse/prod"
  tenant            = module.lakehouse.tenants["customers"]
  lf_tag_vocabulary = module.lakehouse.lf_tag_vocabulary
}
```

Before the first apply:

- Add the principal that runs Terraform to the module's
  `governance_config.direct_access_exempt_principal_arns`. The table bucket
  policy denies `s3tables:CreateTable` to everyone else.
- Grant that principal `ASSOCIATE` on the LF-tags it assigns.

Tables have `prevent_destroy` and ignore later `metadata` changes, because
the provider replaces a table, and drops its data, on any schema change.
Apply schema changes with an engine DDL step. Partitioning and sort order
are not supported by the provider yet.

### dbt

The output is a project fragment. Add its directories to `dbt_project.yml`:

```yaml
model-paths: ["models", "customer-360/generated/dbt/prod/models"]
macro-paths: ["macros", "customer-360/generated/dbt/prod/macros"]
test-paths: ["tests", "customer-360/generated/dbt/prod/tests"]
```

The model SQL stays in your project. The generated properties enforce the
contract's column types, so each model must select exactly those columns.
The output needs dbt-core 1.12.

## Test against data

Fixture tests need no credentials. Put one CSV or Parquet file per schema
object in `tests/fixtures/<contract file name without .odcs.yaml>/` and run
`dpspec test --level fixture`. Give every quality rule an `id`, so its result
can be reported (`TST005`).

Live tests against a deployed platform are not available yet.
