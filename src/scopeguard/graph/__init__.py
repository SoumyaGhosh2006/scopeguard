"""Public DependencyGraph facade for ScopeGuard's incremental code graph."""

from __future__ import annotations

from collections.abc import Iterable

from scopeguard.graph.ranking import (
    compute_pagerank,
    top_k_callers,
    top_k_violations,
)
from scopeguard.graph.store import GraphStore
from scopeguard.graph.traversal import (
    ImpactResult,
    compute_average_confidence,
    reverse_bfs,
)
from scopeguard.ir.models import FileIR, Violation

__all__ = [
    "DependencyGraph",
    "GraphStore",
    "ImpactResult",
    "compute_average_confidence",
    "compute_pagerank",
    "reverse_bfs",
    "top_k_callers",
    "top_k_violations",
]


class DependencyGraph:
    """Facade implementing GraphEngineProtocol with cached PageRank scores."""

    def __init__(self, store: GraphStore | None = None) -> None:
        self._store = store if store is not None else GraphStore()
        self._pagerank_cache: dict[str, float] | None = None

    @property
    def store(self) -> GraphStore:
        """Expose the underlying GraphStore."""
        return self._store

    def patch_file_ir(self, file_ir: FileIR) -> None:
        """Incrementally patch a single file and invalidate cached PageRank."""
        self._store.patch_file_ir(file_ir)
        self._pagerank_cache = None

    def remove_file(self, file_path: str) -> None:
        """Remove a file from the graph and invalidate cached PageRank."""
        self._store.remove_file(file_path)
        self._pagerank_cache = None

    def update_files(self, file_irs: list[FileIR]) -> None:
        """Incrementally update multiple files and invalidate cached PageRank."""
        for file_ir in file_irs:
            self._store.patch_file_ir(file_ir)
        if file_irs:
            self._pagerank_cache = None

    def impact(
        self,
        seed_symbol_ids: Iterable[str],
        max_depth: int = 3,
    ) -> ImpactResult:
        """Return full ImpactResult (depths + files) from bounded Reverse BFS."""
        return reverse_bfs(self._store, seed_symbol_ids, max_depth=max_depth)

    def reverse_bfs(
        self,
        symbol_ids: list[str],
        max_hops: int = 3,
    ) -> set[str]:
        """Return impacted caller symbol IDs within max_hops."""
        return set(self.impact(symbol_ids, max_depth=max_hops).impacted_depths.keys())

    def pagerank_scores(self) -> dict[str, float]:
        """Return cached PageRank scores, recomputing only after mutations."""
        if self._pagerank_cache is None:
            self._pagerank_cache = compute_pagerank(self._store)
        return self._pagerank_cache

    def average_confidence(self, file_paths: Iterable[str]) -> float:
        """Return mean ReferenceEdge.confidence across edges touching file_paths."""
        return compute_average_confidence(self._store, file_paths)

    def top_k_callers(
        self,
        caller_ids: Iterable[str],
        k: int = 5,
    ) -> list[tuple[str, float]]:
        """Return up to k (caller_id, pagerank) pairs ranked descending."""
        return top_k_callers(caller_ids, self.pagerank_scores(), k=k)

    def top_k_violations(
        self,
        violations: Iterable[Violation],
        k: int = 5,
    ) -> list[Violation]:
        """Return up to k Violations ranked BLOCK before WARN."""
        return top_k_violations(violations, k=k)
