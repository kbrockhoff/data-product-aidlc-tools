"""REF012: cycles in the product dependency graph (spec FR-017)."""

from __future__ import annotations

from dpspec.findings import Finding, Severity
from dpspec.model.resolve import Model


def check(model: Model) -> list[Finding]:
    graph: dict[str, set[str]] = {}
    for dep in model.dependencies:
        if dep.producer is not None and dep.producer != dep.consumer:
            graph.setdefault(dep.consumer, set()).add(dep.producer)

    findings: list[Finding] = []
    reported: set[frozenset[str]] = set()
    state: dict[str, int] = {}  # 1 visiting, 2 done
    stack: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if state.get(nxt) == 1:
                cycle = stack[stack.index(nxt) :]
                key = frozenset(cycle)
                if key not in reported:
                    reported.add(key)
                    start = min(cycle)
                    ordered = cycle[cycle.index(start) :] + cycle[: cycle.index(start)]
                    product = model.product(start)
                    doc = product.files.bitol if product else None
                    findings.append(
                        Finding(
                            "REF012",
                            Severity.ERROR,
                            "dependency cycle: " + " -> ".join([*ordered, start]),
                            doc.location("/inputPorts") if doc else None,
                            "Remove one of the input ports so products depend in one direction.",
                        )
                    )
            elif nxt not in state:
                visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if node not in state:
            visit(node)
    return findings
