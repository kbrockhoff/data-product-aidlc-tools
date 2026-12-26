# Changelog

## 0.1.0 (2026-12-24)


### Features

* add access policy path checks and not-validated warning ([769d6cf](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/769d6cf6cd90d748b4f5cfcb967ea401afee3056))
* add component and binding schemas with link and secret checks ([01648a5](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/01648a5c6770fe7e0a1b33affca82a7d401314ea))
* add dpspec CLI with lint, diff, translate, and fixture tests ([e3c26e6](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/e3c26e6aef74346b0845ba624619e7cd53e59fbc))
* add init and lint commands with text, JSON, and GitHub output ([7d0bcc9](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/7d0bcc97f9e4250775538fb8b3ed56eff10844bd))
* add layer consistency rules between business and technical documents ([3fa44d3](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/3fa44d3c65dd215f9c6921f02f599fc2f557776b))
* add lint rule registry, rules, and dpspec.yaml configuration ([5947017](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/5947017218d0e35094dbb25894bf568b3d572f6b))
* add strict schema profiles for the pinned standards ([5e47297](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/5e4729703c051710a07bfd785738a335558010c2))
* **aws-lakehouse:** leave Lake Formation tags to authztools ([096ad4c](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/096ad4cbff9229e4e2f491d8290d216b11241609))
* **ci:** add the reusable dpspec workflow and --affected-since ([6fa98bb](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/6fa98bb5030cd664313d7b263311090d49c2b739))
* **diff:** add compatibility diff against a git base ref ([8158b4a](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/8158b4a8a63cd3ccde6c2b6d860b7803371f4212))
* **examples:** replace placeholder policy with an authztools project ([7a86147](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/7a861470bfacbe23de93e676da18b401e0a9c2a4))
* integrate authztools for access policy validation ([25fff98](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/25fff985345a87bec00663240482590e358dab50))
* **lint:** validate access policies with authztools and match roles ([f5e2ad7](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/f5e2ad7b37b0efd332ee6d7dee2bbab6b777ac11))
* load products with positions and resolve references ([04601a8](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/04601a8dbcc19b30d692c307018b86cf6aa4fd30))
* **test:** add fixture tests and a sample third-party translator ([69358d6](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/69358d6a6e14b7ae09b81564d0a3392a53b18ced))
* **translate:** add translator plugins with AWS lakehouse and dbt targets ([6efe3d5](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/6efe3d5dc891dc70d568b0d30446ef811b70c364))


### Bug Fixes

* address the review of the dpspec pull request ([c0f8082](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/c0f80829a8cd5a29fd561239a94b4ff8dec1043b))
* **authz:** address PR [#8](https://github.com/kbrockhoff/data-product-aidlc-tools/issues/8) review findings ([90d0f94](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/90d0f9423581dca4ec52bb0117d7d04ccd4f8403))
* **lint:** say --no-authz skipped authztools in ACC100 ([5e304b0](https://github.com/kbrockhoff/data-product-aidlc-tools/commit/5e304b0f1838568a83f84671a9e76182918bc43f))
