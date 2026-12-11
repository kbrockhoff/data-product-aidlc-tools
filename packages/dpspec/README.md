# dpspec

`dpspec` lints, diffs, tests, and translates data product specifications
written in open standards: [ODPI ODPS 4.2](https://opendataproducts.org) for the
business layer, [Bitol ODPS 1.1.0](https://github.com/bitol-io/open-data-product-standard)
for the technical layer, and [ODCS 3.2.0](https://github.com/bitol-io/open-data-contract-standard)
for data contracts.

```bash
uv tool install "dpspec[test]==0.1.0" --with "dpspec-dbt==0.1.0"
dpspec init "Customer 360"        # scaffold a product that lints clean
dpspec lint .                     # schemas, references, layer consistency, policy
dpspec diff . --base origin/main  # breaking contract changes
dpspec test . --level fixture     # contract quality rules on sample data
dpspec translate . --check        # committed platform definitions are current
```

The `test` extra adds [datacontract-cli](https://github.com/datacontract/datacontract-cli)
for fixture tests. Translators are separate packages, loaded only from an allow
list: [dpspec-aws-lakehouse](https://pypi.org/project/dpspec-aws-lakehouse/) and
[dpspec-dbt](https://pypi.org/project/dpspec-dbt/).

- [Adopting dpspec in a product repository](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/adopting.md)
- [Command-line reference](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/reference/cli.md)
- [Rule reference](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/reference/rules.md)
- [Changelog](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/packages/dpspec/CHANGELOG.md)
