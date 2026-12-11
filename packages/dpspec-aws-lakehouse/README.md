# dpspec-aws-lakehouse

A [dpspec](https://pypi.org/project/dpspec/) translator for the AWS lakehouse
built with `terraform-aws-lakehouse`. From a data product specification and a
binding, it generates a Terraform module with one Iceberg
`aws_s3tables_table` per table and Lake Formation tag assignments
(`aws_lakeformation_resource_lf_tag`) for sensitivity, regulations, and domain.

```bash
uv tool install "dpspec==0.1.0" --with "dpspec-aws-lakehouse==0.1.0"
dpspec translate .
```

A classification or regulation the target cannot enforce fails the run and
writes nothing.

- [Translator reference](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/reference/translators.md)
- [Deploying the output](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/docs/adopting.md#aws-lakehouse)
- [Changelog](https://github.com/kbrockhoff/data-product-aidlc-tools/blob/main/packages/dpspec-aws-lakehouse/CHANGELOG.md)
