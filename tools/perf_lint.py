"""Time lint on a repository of at least 100 products (spec NFR-003, SC-009).

The products are copies of examples/, in groups of the seven examples. Each
group gets its own product ids and UUIDs (derived deterministically), so ids
stay unique and references between products in a group still resolve. The
copies must lint without errors; the run fails when lint takes longer than
the budget.

    python tools/perf_lint.py                 # 100 products, 30 second budget
    python tools/perf_lint.py --products 200 --budget 60
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

from dpspec.findings import Severity
from dpspec.lint import lint
from dpspec.model.loader import BITOL_FILE, find_product_dirs

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
PRODUCT_ID = re.compile(r"^id: (\S+)$", re.MULTILINE)
NAMESPACE = uuid.UUID("6f1d3c2e-4b5a-4c8d-9e7f-0a1b2c3d4e5f")


def _product_ids() -> list[str]:
    ids: list[str] = []
    for directory in find_product_dirs(EXAMPLES):
        match = PRODUCT_ID.search((directory / BITOL_FILE).read_text("utf-8"))
        if match:
            ids.append(match.group(1))
    return sorted(ids, key=len, reverse=True)  # replace longer ids first


def generate(target: Path, products: int) -> int:
    """Write at least ``products`` products under ``target``. Return how many."""
    sources = find_product_dirs(EXAMPLES)
    slugs = _product_ids()
    groups = -(-products // len(sources))
    for group in range(groups):
        for source in sources:
            destination = target / f"g{group:03d}" / source.name
            shutil.copytree(source, destination, ignore=shutil.ignore_patterns("generated"))
            for path in destination.rglob("*.yaml"):
                text = path.read_text("utf-8")
                text = UUID.sub(
                    lambda m, g=group: str(uuid.uuid5(NAMESPACE, f"{g}:{m.group(0)}")), text
                )
                for slug in slugs:
                    text = re.sub(
                        rf"^(\s*(?:id|productID): ){re.escape(slug)}$",
                        rf"\g<1>{slug}-g{group:03d}",
                        text,
                        flags=re.MULTILINE,
                    )
                path.write_text(text, "utf-8")
    return groups * len(sources)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Time dpspec lint on many products.")
    parser.add_argument("--products", type=int, default=100)
    parser.add_argument("--budget", type=float, default=30.0, help="Seconds.")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="dpspec-perf-") as tmp:
        root = Path(tmp)
        count = generate(root, args.products)
        lint(EXAMPLES)  # warm imports and compiled validators, as a CI process would be
        start = time.perf_counter()
        result = lint(root)
        elapsed = time.perf_counter() - start
    errors = [f for f in result.findings if f.severity is Severity.ERROR]
    print(
        f"lint of {len(result.model.products)} products took {elapsed:.2f}s"
        f" (budget {args.budget:.0f}s); {len(errors)} error(s)"
    )
    for finding in errors[:10]:
        location = finding.location.file if finding.location else ""
        print(f"  {finding.rule_id} {location}: {finding.message}", file=sys.stderr)
    if len(result.model.products) < count or errors:
        return 1
    return 0 if elapsed <= args.budget else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
