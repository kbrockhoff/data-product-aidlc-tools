"""Release tags name one package and its exact version (FR-061, FR-074)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import release_tag


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name, version in (("dpspec", "1.2.0"), ("dpspec-dbt", "0.3.1")):
        directory = tmp_path / "packages" / name
        directory.mkdir(parents=True)
        (directory / "pyproject.toml").write_text(
            f'[project]\nname = "{name}"\nversion = "{version}"\n', encoding="utf-8"
        )
    return tmp_path


@pytest.mark.parametrize(
    ("tag", "expected"),
    [("dpspec-v1.2.0", ("dpspec", "1.2.0")), ("dpspec-dbt-v0.3.1", ("dpspec-dbt", "0.3.1"))],
)
def test_valid_tags(root: Path, tag: str, expected: tuple[str, str]) -> None:
    assert release_tag.check(tag, root) == expected


@pytest.mark.parametrize(
    ("tag", "message"),
    [
        ("v1.2.0", "is not"),
        ("dpspec-1.2.0", "is not"),
        ("dpspec-v1.2", "is not"),
        ("dpspec-v1.3.0", "pyproject.toml has 1.2.0"),
        ("dpspec-airflow-v1.0.0", "not one of"),
    ],
)
def test_invalid_tags(root: Path, tag: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        release_tag.check(tag, root)


def test_release_please_covers_every_package_with_matching_tags() -> None:
    config = json.loads((release_tag.ROOT / "release-please-config.json").read_text("utf-8"))
    manifest = json.loads((release_tag.ROOT / ".release-please-manifest.json").read_text("utf-8"))
    packages = release_tag.packages()
    assert set(packages) == {"dpspec", "dpspec-aws-lakehouse", "dpspec-dbt"}
    assert set(config["packages"]) == {f"packages/{name}" for name in packages}
    assert set(manifest) == set(config["packages"])
    assert config["tag-separator"] == "-" and config["include-v-in-tag"] is True
    for path, package in config["packages"].items():
        name = path.removeprefix("packages/")
        assert package["package-name"] == package["component"] == name
        # The tag release-please creates is the tag release_tag.py accepts.
        tag = f"{package['component']}{config['tag-separator']}v{packages[name]}"
        assert release_tag.check(tag) == (name, packages[name])
