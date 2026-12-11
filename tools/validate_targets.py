"""Validate committed translator output with each target's own tools (plan Phase 4, FR-070).

For every ``<product>/generated/<target>/<environment>/`` directory under the
given root:

- ``aws-lakehouse``: ``terraform init -backend=false`` and ``terraform validate``;
- ``dbt``: a throwaway dbt project that includes the generated models, macros,
  and tests, with one model per generated model. When the product has CSV
  fixtures in ``tests/fixtures/<contract>/<object>.csv`` the models read them
  and ``dbt build`` runs the enforced contracts and data tests on DuckDB;
  otherwise ``dbt parse`` checks the YAML.

dbt runs through ``uvx`` with exact versions, so it is not a workspace
dependency. Needs ``terraform`` and ``uv`` on PATH and network access to fetch
the AWS provider and dbt. Exit status is non-zero when any validation fails.

    python tools/validate_targets.py examples
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

DBT = ["uvx", "--from", "dbt-core==1.12.8", "--with", "dbt-duckdb==1.11.1", "dbt"]

PROJECT = """name: dpspec_validation
version: "1.0.0"
profile: dpspec_validation
model-paths: ["models", "generated/models"]
macro-paths: ["generated/macros"]
test-paths: ["generated/tests"]
"""

PROFILES = """dpspec_validation:
  target: dev
  outputs:
    dev:
      type: duckdb
      path: ":memory:"
"""


def run(command: list[str], cwd: Path) -> bool:
    print(f"$ {' '.join(command)}  (in {cwd})", flush=True)
    result = subprocess.run(command, cwd=cwd, check=False)
    return result.returncode == 0


def validate_terraform(directory: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="dpspec-tf-") as tmp:
        work = Path(tmp) / "module"
        shutil.copytree(directory, work)
        return run(
            ["terraform", "init", "-backend=false", "-input=false", "-no-color"], work
        ) and run(["terraform", "validate", "-no-color"], work)


def _fixtures(product: Path, model: str) -> Path | None:
    found = sorted((product / "tests" / "fixtures").glob(f"*/{model}.csv"))
    return found[0].resolve() if found else None


def validate_dbt(directory: Path, product: Path) -> bool:
    properties = directory / "models" / "_dpspec_models.yml"
    loader: Any = YAML(typ="safe", pure=True)
    data: Any = loader.load(properties.read_text("utf-8")) if properties.is_file() else {}
    models: list[dict[str, Any]] = list(data.get("models", [])) if data else []
    with tempfile.TemporaryDirectory(prefix="dpspec-dbt-") as tmp:
        work = Path(tmp)
        shutil.copytree(directory, work / "generated")
        (work / "models").mkdir()
        (work / "dbt_project.yml").write_text(PROJECT, "utf-8")
        (work / "profiles.yml").write_text(PROFILES, "utf-8")
        all_fixtures = True
        for model in models:
            columns = model.get("columns", [])
            fixture = _fixtures(product, model["name"])
            all_fixtures = all_fixtures and fixture is not None
            select = ",\n  ".join(
                f"cast({c['name']} as {c.get('data_type', 'varchar')}) as {c['name']}"
                if fixture
                else f"cast(null as {c.get('data_type', 'varchar')}) as {c['name']}"
                for c in columns
            )
            source = f"from read_csv('{fixture}', all_varchar = true)" if fixture else "limit 0"
            if not fixture:
                select = select or "1 as placeholder"
            (work / "models" / f"{model['name']}.sql").write_text(
                f"select\n  {select}\n{source}\n", "utf-8"
            )
        command = "build" if models and all_fixtures else "parse"
        return run([*DBT, command, "--profiles-dir", "."], work)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root: Path = args.root
    failures: list[str] = []
    directories = sorted(root.glob("**/generated/*/*"))
    for directory in directories:
        if not directory.is_dir():
            continue
        target = directory.parent.name
        product = directory.parent.parent.parent
        if target == "aws-lakehouse":
            ok = validate_terraform(directory)
        elif target == "dbt":
            ok = validate_dbt(directory, product)
        else:
            print(f"skip {directory}: no validator for target {target}")
            continue
        if not ok:
            failures.append(str(directory))
    if not directories:
        print(f"no generated output under {root}")
        return 1
    for failure in failures:
        print(f"FAILED: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
