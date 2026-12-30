"""Unit tests for cycle-safe Reverse BFS and edge-confidence scoring."""

from __future__ import annotations

import pytest

from scopeguard.graph.store import GraphStore
from scopeguard.graph.traversal import (
    ImpactResult,
    compute_average_confidence,
    reverse_bfs,
)
from scopeguard.ir.models import FileIR, ReferenceEdge, SymbolKind, SymbolNode


def _sym(
    sym_id: str,
    file_path: str,
    kind: SymbolKind = "function",
) -> SymbolNode:
    name = sym_id.split("::")[-1]
    return SymbolNode(
        id=sym_id,
        name=name,
        kind=kind,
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


def test_linear_four_hop_chain_excludes_hop_four() -> None:
    store = GraphStore()
    _add_file(store, "seed.py", [_sym("seed.py::s0", "seed.py")], [])
    _add_file(
        store,
        "h1.py",
        [_sym("h1.py::s1", "h1.py")],
        [ReferenceEdge("h1.py::s1", "seed.py::s0", "calls", 1.0)],
    )
    _add_file(
        store,
        "h2.py",
        [_sym("h2.py::s2", "h2.py")],
        [ReferenceEdge("h2.py::s2", "h1.py::s1", "imports", 1.0)],
    )
    _add_file(
        store,
        "h3.py",
        [_sym("h3.py::s3", "h3.py")],
        [ReferenceEdge("h3.py::s3", "h2.py::s2", "extends", 1.0)],
    )
    _add_file(
        store,
        "h4.py",
        [_sym("h4.py::s4", "h4.py")],
        [ReferenceEdge("h4.py::s4", "h3.py::s3", "calls", 1.0)],
    )

    result = reverse_bfs(store, ["seed.py::s0"], max_depth=3)

    assert isinstance(result, ImpactResult)
    assert result.impacted_depths == {
        "h1.py::s1": 1,
        "h2.py::s2": 2,
        "h3.py::s3": 3,
    }
    assert "h4.py::s4" not in result.impacted_depths
    assert "seed.py::s0" not in result.impacted_depths
    assert result.impacted_files == {"h1.py", "h2.py", "h3.py"}


def test_max_depth_zero_and_one_gating() -> None:
    store = GraphStore()
    _add_file(store, "a.py", [_sym("a.py::fa", "a.py")], [])
    _add_file(
        store,
        "b.py",
        [_sym("b.py::fb", "b.py")],
        [ReferenceEdge("b.py::fb", "a.py::fa", "calls", 1.0)],
    )
    _add_file(
        store,
        "c.py",
        [_sym("c.py::fc", "c.py")],
        [ReferenceEdge("c.py::fc", "b.py::fb", "calls", 1.0)],
    )

    assert reverse_bfs(store, ["a.py::fa"], max_depth=0) == ImpactResult({}, set())
    assert reverse_bfs(store, ["a.py::fa"], max_depth=-1) == ImpactResult({}, set())

    depth_one = reverse_bfs(store, ["a.py::fa"], max_depth=1)
    assert depth_one.impacted_depths == {"b.py::fb": 1}
    assert depth_one.impacted_files == {"b.py"}


def test_two_node_mutual_recursion_cycle_terminates() -> None:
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
        [ReferenceEdge("b.py::fb", "a.py::fa", "calls", 1.0)],
    )

    result = reverse_bfs(store, ["a.py::fa"], max_depth=3)
    assert result.impacted_depths == {"b.py::fb": 1}
    assert result.impacted_files == {"b.py"}


def test_three_node_cycle_terminates_with_shortest_hops() -> None:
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
        [ReferenceEdge("b.py::fb", "c.py::fc", "calls", 1.0)],
    )
    _add_file(
        store,
        "c.py",
        [_sym("c.py::fc", "c.py")],
        [ReferenceEdge("c.py::fc", "a.py::fa", "calls", 1.0)],
    )

    # Reverse edges: a <- c <- b <- a
    result = reverse_bfs(store, ["a.py::fa"], max_depth=3)
    assert result.impacted_depths == {
        "c.py::fc": 1,
        "b.py::fb": 2,
    }
    assert "a.py::fa" not in result.impacted_depths
    assert result.impacted_files == {"b.py", "c.py"}


def test_diamond_graph_records_shortest_hop_distance() -> None:
    store = GraphStore()
    _add_file(store, "d.py", [_sym("d.py::fd", "d.py")], [])
    _add_file(
        store,
        "b.py",
        [_sym("b.py::fb", "b.py")],
        [ReferenceEdge("b.py::fb", "d.py::fd", "calls", 1.0)],
    )
    _add_file(
        store,
        "c.py",
        [_sym("c.py::fc", "c.py")],
        [
            ReferenceEdge("c.py::fc", "b.py::fb", "calls", 1.0),
            ReferenceEdge("c.py::fc", "d.py::fd", "calls", 1.0),
        ],
    )
    _add_file(
        store,
        "a.py",
        [_sym("a.py::fa", "a.py")],
        [ReferenceEdge("a.py::fa", "c.py::fc", "calls", 1.0)],
    )

    result = reverse_bfs(store, ["d.py::fd"], max_depth=3)
    assert result.impacted_depths == {
        "b.py::fb": 1,
        "c.py::fc": 1,
        "a.py::fa": 2,
    }
    assert result.impacted_files == {"a.py", "b.py", "c.py"}


def test_edge_kind_filtering_skips_contains_by_default() -> None:
    store = GraphStore()
    _add_file(
        store,
        "mod.py",
        [
            _sym("mod.py", "mod.py", kind="file"),
            _sym("mod.py::fn", "mod.py"),
        ],
        [ReferenceEdge("mod.py", "mod.py::fn", "contains", 1.0)],
    )
    _add_file(
        store,
        "caller.py",
        [_sym("caller.py::c", "caller.py")],
        [ReferenceEdge("caller.py::c", "mod.py::fn", "calls", 1.0)],
    )
    _add_file(
        store,
        "importer.py",
        [_sym("importer.py", "importer.py", kind="file")],
        [ReferenceEdge("importer.py", "mod.py::fn", "imports", 1.0)],
    )

    default_res = reverse_bfs(store, ["mod.py::fn"])
    assert default_res.impacted_depths == {
        "caller.py::c": 1,
        "importer.py": 1,
    }
    assert "mod.py" not in default_res.impacted_depths

    calls_only = reverse_bfs(store, ["mod.py::fn"], edge_kinds=("calls",))
    assert calls_only.impacted_depths == {"caller.py::c": 1}


def test_unknown_and_disconnected_seeds_return_empty() -> None:
    store = GraphStore()
    _add_file(store, "iso.py", [_sym("iso.py::alone", "iso.py")], [])

    assert reverse_bfs(store, ["missing.py::ghost"]) == ImpactResult({}, set())
    assert reverse_bfs(store, ["iso.py::alone"]) == ImpactResult({}, set())


def test_compute_average_confidence_mixed_and_deduplicated() -> None:
    store = GraphStore()
    _add_file(
        store,
        "a.py",
        [
            _sym("a.py::f1", "a.py"),
            _sym("a.py::f2", "a.py"),
        ],
        [
            # Internal edge touching a.py (should be counted once).
            ReferenceEdge("a.py::f1", "a.py::f2", "calls", 1.0),
            # Shared edge between a.py and b.py (should be counted once).
            ReferenceEdge("a.py::f2", "b.py::g", "calls", 0.3),
        ],
    )
    _add_file(
        store,
        "b.py",
        [_sym("b.py::g", "b.py")],
        [ReferenceEdge("b.py::g", "c.py::h", "calls", 0.3)],
    )
    _add_file(store, "c.py", [_sym("c.py::h", "c.py")], [])

    # Edges touching a.py: {1.0, 0.3} -> 0.65
    assert compute_average_confidence(store, ["./a.py"]) == pytest.approx(0.65)
    # Edges touching a.py and b.py: {1.0, 0.3, 0.3} -> 1.6 / 3
    assert compute_average_confidence(store, ["a.py", "b.py"]) == pytest.approx(1.6 / 3)


def test_compute_average_confidence_empty_and_unknown_return_one() -> None:
    store = GraphStore()
    _add_file(store, "empty.py", [_sym("empty.py::fn", "empty.py")], [])

    assert compute_average_confidence(store, ["empty.py"]) == 1.0
    assert compute_average_confidence(store, ["does_not_exist.py"]) == 1.0
    assert compute_average_confidence(store, []) == 1.0
