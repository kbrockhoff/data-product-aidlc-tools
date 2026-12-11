"""Check a release tag and print the package it releases (spec FR-061, FR-074).

Each workspace package is released on its own. release-please tags it
``<package>-v<version>``, for example ``dpspec-v0.2.0`` or
``dpspec-dbt-v0.1.3``, and release.yml checks that the version equals the one
in the package's pyproject.toml before publishing. Prints GitHub Actions
outputs::

    package=dpspec-dbt
    version=0.1.3

    python tools/release_tag.py dpspec-dbt-v0.1.3
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = re.compile(r"^(?P<package>[a-z][a-z0-9-]*?)-v(?P<version>\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)$")


def packages(root: Path = ROOT) -> dict[str, str]:
    """Workspace package name -> version."""
    found: dict[str, str] = {}
    for path in sorted((root / "packages").glob("*/pyproject.toml")):
        project = tomllib.loads(path.read_text("utf-8"))["project"]
        found[str(project["name"])] = str(project["version"])
    return found


def check(tag: str, root: Path = ROOT) -> tuple[str, str]:
    """Return (package, version) for ``tag``, or raise ValueError."""
    match = TAG.match(tag)
    if match is None:
        raise ValueError(f"tag {tag!r} is not <package>-v<major>.<minor>.<patch>")
    package, version = match.group("package"), match.group("version")
    known = packages(root)
    if package not in known:
        raise ValueError(f"tag {tag!r} names {package!r}, not one of {sorted(known)}")
    if known[package] != version:
        raise ValueError(
            f"tag {tag!r} is version {version}, but {package} pyproject.toml has {known[package]}"
        )
    return package, version


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: release_tag.py <tag>", file=sys.stderr)
        return 2
    try:
        package, version = check(argv[1])
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"package={package}")
    print(f"version={version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
