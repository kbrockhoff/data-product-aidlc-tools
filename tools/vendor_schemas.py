#!/usr/bin/env python3
"""Vendor and verify the official JSON Schemas of the pinned standards.

The manifest, packages/dpspec/src/dpspec/schemas/official/sources.json, pins
each schema to a repository commit and a SHA-256 checksum.

    python tools/vendor_schemas.py            # verify vendored files offline
    python tools/vendor_schemas.py --update   # download, verify, and write

--update downloads each file from raw.githubusercontent.com at the pinned
commit and refuses to write it unless its checksum matches the manifest. To
upgrade a standard, change the commit and checksum in the manifest in a
reviewed change, then run --update.

Exit codes: 0 all files match, 1 a file is missing or differs, 2 usage or
network error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OFFICIAL = ROOT / "packages" / "dpspec" / "src" / "dpspec" / "schemas" / "official"
MANIFEST = OFFICIAL / "sources.json"
RAW = "https://raw.githubusercontent.com/{owner_repo}/{commit}/{source}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def raw_url(entry: dict) -> str:
    prefix = "https://github.com/"
    repo = entry["repository"]
    if not repo.startswith(prefix):
        raise ValueError(f"unsupported repository URL: {repo}")
    return RAW.format(
        owner_repo=repo[len(prefix) :].rstrip("/"),
        commit=entry["commit"],
        source=entry["source"],
    )


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "dpspec-vendor-schemas"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def check(entries: list[dict]) -> int:
    failures = 0
    for entry in entries:
        path = OFFICIAL / entry["path"]
        if not path.is_file():
            print(f"MISSING  {entry['standard']} {entry['version']}: {path.relative_to(ROOT)}")
            failures += 1
            continue
        actual = sha256(path.read_bytes())
        if actual != entry["sha256"]:
            print(
                f"CHANGED  {entry['standard']} {entry['version']}: {path.relative_to(ROOT)}"
                f" sha256 {actual} != {entry['sha256']}"
            )
            failures += 1
        else:
            print(f"OK       {entry['standard']} {entry['version']}: {path.relative_to(ROOT)}")
    return 1 if failures else 0


def update(entries: list[dict]) -> int:
    for entry in entries:
        url = raw_url(entry)
        try:
            data = download(url)
        except (urllib.error.URLError, TimeoutError) as error:
            print(f"ERROR    {url}: {error}", file=sys.stderr)
            return 2
        actual = sha256(data)
        if actual != entry["sha256"]:
            print(
                f"REFUSED  {entry['standard']} {entry['version']}: downloaded sha256 {actual}"
                f" does not match manifest {entry['sha256']}",
                file=sys.stderr,
            )
            return 1
        json.loads(data)  # must be valid JSON
        path = OFFICIAL / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"WROTE    {entry['standard']} {entry['version']}: {path.relative_to(ROOT)}")
    return check(entries)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Vendor and verify the official JSON Schemas of the pinned standards."
    )
    parser.add_argument("--update", action="store_true", help="download and write the pinned files")
    args = parser.parse_args(argv)
    try:
        entries = json.loads(MANIFEST.read_text(encoding="utf-8"))["schemas"]
    except (OSError, ValueError, KeyError) as error:
        print(f"ERROR    cannot read manifest {MANIFEST}: {error}", file=sys.stderr)
        return 2
    return update(entries) if args.update else check(entries)


if __name__ == "__main__":
    sys.exit(main())
