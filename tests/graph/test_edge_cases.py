"""Edge-case and scale sanity tests for DependencyGraph."""

from __future__ import annotations

import time

import pytest

from scopeguard.graph import DependencyGraph
from scopeguard.ir.models import FileIR, ReferenceEdge, SymbolNode
from scopeguard.ir.protocols import GraphEngineProtocol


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


def _file_ir(
    file_path: str,
    symbols: list[SymbolNode],
    edges: list[ReferenceEdge],
    blob_sha: str = "sha1",
) -> FileIR:
    return FileIR(
        file_path=file_path,
        blob_sha=blob_sha,
        language="python",
        symbols=tuple(symbols),
        edges=tuple(edges),
    )


def test_empty_repository_graph() -> None:
    graph: GraphEngineProtocol = DependencyGraph()
    assert graph.pagerank_scores() == {}
    assert graph.reverse_bfs(["missing.py::f"]) == set()
    assert isinstance(graph, DependencyGraph)
    assert graph.average_confidence(["missing.py"]) == 1.0
    assert graph.top_k_callers([]) == []


def test_single_file_graph_without_cross_file_calls() -> None:
    graph = DependencyGraph()
    graph.update_files(
        [
            _file_ir(
                "solo.py",
                [_sym("solo.py::a", "solo.py"), _sym("solo.py::b", "solo.py")],
                [],
            )
        ]
    )

    scores = graph.pagerank_scores()
    assert sum(scores.values()) == pytest.approx(1.0)
    assert graph.reverse_bfs(["solo.py::a"]) == set()
    assert graph.average_confidence(["solo.py"]) == 1.0


def test_repeated_patching_deletion_and_pagerank_cache_invalidation() -> None:
    graph = DependencyGraph()
    graph.patch_file_ir(
        _file_ir("b.py", [_sym("b.py::fb", "b.py")], [], blob_sha="b1")
    )
    graph.patch_file_ir(
        _file_ir(
            "a.py",
            [_sym("a.py::fa", "a.py")],
            [ReferenceEdge("a.py::fa", "b.py::fb", "calls", 1.0)],
            blob_sha="a1",
        )
    )

    # First read populates cache; second read reuses the exact same dict object.
    scores_v1 = graph.pagerank_scores()
    assert graph.pagerank_scores() is scores_v1
    assert scores_v1["b.py::fb"] > scores_v1["a.py::fa"]

    # Re-patch a.py removing the call edge -> cache invalidates and recomputes.
    graph.patch_file_ir(
        _file_ir("a.py", [_sym("a.py::fa", "a.py")], [], blob_sha="a2")
    )
    scores_v2 = graph.pagerank_scores()
    assert scores_v2 is not scores_v1
    assert scores_v2["a.py::fa"] == pytest.approx(scores_v2["b.py::fb"])

    # Remove a.py -> cache invalidates again and leaves only b.py::fb.
    graph.remove_file("a.py")
    scores_v3 = graph.pagerank_scores()
    assert scores_v3 is not scores_v2
    assert list(scores_v3.keys()) == ["b.py::fb"]
    assert scores_v3["b.py::fb"] == pytest.approx(1.0)

    # Deleting the same path again is a clean no-op.
    graph.remove_file("a.py")
    assert graph.reverse_bfs(["b.py::fb"]) == set()


def test_windows_backslash_paths_normalized_cleanly() -> None:
    graph = DependencyGraph()
    graph.patch_file_ir(
        _file_ir(
            r".\src\pkg\mod.py",
            [_sym("src/pkg/mod.py::fn", "src/pkg/mod.py")],
            [],
        )
    )
    assert len(graph.store.get_file_symbols("src/pkg/mod.py")) == 1
    graph.remove_file(r"src\pkg\mod.py")
    assert graph.store.get_file_symbols("src/pkg/mod.py") == ()
    assert graph.pagerank_scores() == {}


def test_500_node_synthetic_graph_speed_sanity() -> None:
    graph = DependencyGraph()
    file_irs = [
        _file_ir(
            f"mod_{i}.py",
            [_sym(f"mod_{i}.py::f", f"mod_{i}.py")],
            [ReferenceEdge(f"mod_{i}.py::f", f"mod_{i - 1}.py::f", "calls", 1.0)]
            if i > 0
            else [],
        )
        for i in range(500)
    ]
    graph.update_files(file_irs)

    start = time.perf_counter()
    graph.patch_file_ir(
        _file_ir(
            "mod_250.py",
            [_sym("mod_250.py::f", "mod_250.py")],
            [
                ReferenceEdge("mod_250.py::f", "mod_249.py::f", "calls", 1.0),
                ReferenceEdge("mod_250.py::f", "mod_0.py::f", "calls", 1.0),
            ],
            blob_sha="sha_patched",
        )
    )
    impacted = graph.reverse_bfs(["mod_0.py::f"], max_hops=3)
    scores = graph.pagerank_scores()
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert "mod_250.py::f" in impacted
    assert len(scores) == 500
    assert sum(scores.values()) == pytest.approx(1.0, abs=1e-6)
    assert elapsed_ms < 500.0
