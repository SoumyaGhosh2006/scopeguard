"""Unit tests for Power-Iteration PageRank and bounded Top-K heapq helpers."""

from __future__ import annotations

import pytest

from scopeguard.graph.ranking import (
    compute_pagerank,
    top_k_callers,
    top_k_violations,
)
from scopeguard.graph.store import GraphStore
from scopeguard.ir.models import FileIR, ReferenceEdge, Severity, SymbolNode, Violation


def _sym(sym_id: str, file_path: str) -> SymbolNode:
    name = sym_id.split("::")[-1]
    return SymbolNode(
        id=sym_id,
        name=name,
        kind="function",
        file_path=file_path,
        start_line=1,
        end_line=10,
        loc=10,
        max_nesting=1,
        is_public=True,
        signature_hash=f"sig_{name}",
    )


def _add_file(
    store: GraphStore,
    file_path: str,
    symbols: list[SymbolNode],
    edges: list[ReferenceEdge],
) -> None:
    store.add_file_ir(
        FileIR(
            file_path=file_path,
            blob_sha=f"sha_{file_path}",
            language="python",
            symbols=tuple(symbols),
            edges=tuple(edges),
        )
    )


def _violation(
    rule_id: str,
    severity: Severity,
    file_path: str,
    line: int,
) -> Violation:
    return Violation(
        rule_id=rule_id,
        severity=severity,
        file_path=file_path,
        line=line,
        symbol=f"{file_path}::fn",
        message="msg",
        suggested_action="fix",
    )


def test_pagerank_empty_and_single_node_graphs() -> None:
    empty_store = GraphStore()
    assert compute_pagerank(empty_store) == {}

    single_store = GraphStore()
    _add_file(single_store, "only.py", [_sym("only.py::f", "only.py")], [])
    scores = compute_pagerank(single_store)
    assert scores == {"only.py::f": pytest.approx(1.0)}


def test_pagerank_normalization_and_hub_outranks_leaves() -> None:
    store = GraphStore()
    _add_file(store, "hub.py", [_sym("hub.py::core", "hub.py")], [])
    for i in range(4):
        name = f"leaf{i}.py"
        _add_file(
            store,
            name,
            [_sym(f"{name}::f", name)],
            [ReferenceEdge(f"{name}::f", "hub.py::core", "calls", 1.0)],
        )

    scores = compute_pagerank(store)
    assert sum(scores.values()) == pytest.approx(1.0, abs=1e-9)
    hub_score = scores["hub.py::core"]
    for i in range(4):
        assert hub_score > scores[f"leaf{i}.py::f"]


def test_pagerank_dangling_nodes_and_external_targets_stay_normalized() -> None:
    store = GraphStore()
    _add_file(
        store,
        "a.py",
        [_sym("a.py::fa", "a.py")],
        [
            ReferenceEdge("a.py::fa", "b.py::fb", "calls", 1.0),
            # External target not registered in store should not leak rank mass.
            ReferenceEdge("a.py::fa", "external.py::missing", "calls", 0.3),
        ],
    )
    # b.py::fb has only an unregistered outgoing edge (treated as dangling).
    _add_file(
        store,
        "b.py",
        [_sym("b.py::fb", "b.py")],
        [ReferenceEdge("b.py::fb", "external.py::other", "calls", 0.3)],
    )
    _add_file(store, "iso.py", [_sym("iso.py::alone", "iso.py")], [])

    scores = compute_pagerank(store)
    assert set(scores.keys()) == {"a.py::fa", "b.py::fb", "iso.py::alone"}
    assert sum(scores.values()) == pytest.approx(1.0, abs=1e-9)
    assert scores["b.py::fb"] > scores["a.py::fa"]


def test_pagerank_cyclic_graph_converges_within_max_iter() -> None:
    store = GraphStore()
    _add_file(
        store,
        "a.py",
        [_sym("a.py::fa", "a.py")],
        [ReferenceEdge("a.py::fa", "b.py::fb", "calls", 1.0)],
    )
    _add_file(
        store,
        "b.py",
        [_sym("b.py::fb", "b.py")],
        [
            ReferenceEdge("b.py::fb", "c.py::fc", "imports", 1.0),
            ReferenceEdge("b.py::fb", "a.py::fa", "calls", 1.0),
        ],
    )
    _add_file(
        store,
        "c.py",
        [_sym("c.py::fc", "c.py")],
        [ReferenceEdge("c.py::fc", "a.py::fa", "extends", 1.0)],
    )

    scores_50 = compute_pagerank(store, damping=0.85, epsilon=1e-6, max_iter=50)
    scores_200 = compute_pagerank(store, damping=0.85, epsilon=1e-9, max_iter=200)

    assert sum(scores_50.values()) == pytest.approx(1.0, abs=1e-9)
    for nid in scores_50:
        assert scores_50[nid] == pytest.approx(scores_200[nid], abs=1e-5)


def test_top_k_callers_ordering_ties_and_bounds() -> None:
    scores = {
        "c.py::f": 0.2,
        "a.py::f": 0.2,
        "b.py::f": 0.5,
        "d.py::f": 0.1,
        "e.py::f": 0.2,
    }
    callers = ["c.py::f", "a.py::f", "b.py::f", "d.py::f", "e.py::f", "a.py::f"]

    # N > K with exact 0.2 score ties: keep ascending symbol IDs ("a", "c").
    assert top_k_callers(callers, scores, k=3) == [
        ("b.py::f", 0.5),
        ("a.py::f", 0.2),
        ("c.py::f", 0.2),
    ]
    # N < K returns all unique callers in sorted order.
    assert top_k_callers(["c.py::f", "b.py::f"], scores, k=5) == [
        ("b.py::f", 0.5),
        ("c.py::f", 0.2),
    ]
    # K = 0 returns empty list.
    assert top_k_callers(callers, scores, k=0) == []


def test_top_k_violations_severity_ties_and_bounds() -> None:
    violations = [
        _violation("SG-COCHANGE-MISS", "WARN", "a.py", 1),
        _violation("SG-GUARD-DEL", "BLOCK", "b.py", 20),
        _violation("SG-ASSERT-DEL", "BLOCK", "a.py", 5),
        _violation("SG-SUPPRESS-ADD", "BLOCK", "a.py", 10),
        _violation("SG-ASSERT-DEL", "BLOCK", "a.py", 5),  # identical tie key
        _violation("SG-BLAST-RADIUS", "WARN", "c.py", 3),
    ]

    # N > K: BLOCK strictly above WARN, ordered by (file_path, line, rule_id).
    top3 = top_k_violations(violations, k=3)
    assert [(v.severity, v.file_path, v.line, v.rule_id) for v in top3] == [
        ("BLOCK", "a.py", 5, "SG-ASSERT-DEL"),
        ("BLOCK", "a.py", 5, "SG-ASSERT-DEL"),
        ("BLOCK", "a.py", 10, "SG-SUPPRESS-ADD"),
    ]

    # N < K keeps all items with BLOCK before WARN.
    few = violations[:2]
    top5 = top_k_violations(few, k=5)
    assert [v.rule_id for v in top5] == ["SG-GUARD-DEL", "SG-COCHANGE-MISS"]

    # K = 0 returns empty list.
    assert top_k_violations(violations, k=0) == []
