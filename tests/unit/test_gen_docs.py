"""Generated reference pages are current (NFR-005, FR-074)."""

from __future__ import annotations

import gen_docs


def test_reference_pages_are_current() -> None:
    assert gen_docs.main([]) == 0, "run: uv run python tools/gen_docs.py --write"


def test_every_rule_and_command_is_documented() -> None:
    from dpspec.rules.registry import all_rules

    pages = gen_docs.render()
    assert all(f"| {rule.id} |" in pages["rules.md"] for rule in all_rules())
    for command in ("diff", "init", "lint", "standards", "targets", "test", "translate"):
        assert f"## `dpspec {command}`" in pages["cli.md"]
