# dpspec-dbt

A [dpspec](https://pypi.org/project/dpspec/) translator for dbt 1.12. From a data
product specification and a binding, it generates dbt sources, model
properties with enforced contracts and constraints, classification meta, and
data tests from ODCS quality rules, for DuckDB or Athena.

```bash
uv tool install "dpspec==0.1.0" --with "dpspec-dbt==0.1.0"
dpspec translate .
```

- [Translator reference](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/reference/translators.md)
- [Using the output in a dbt project](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/adopting.md#dbt)
- [Changelog](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/packages/dpspec-dbt/CHANGELOG.md)
