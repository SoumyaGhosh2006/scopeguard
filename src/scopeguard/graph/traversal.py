"""Cycle-safe bounded Reverse BFS and edge-confidence helpers."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

from scopeguard.graph.store import GraphStore
from scopeguard.ir.models import ReferenceEdge

DEFAULT_IMPACT_EDGE_KINDS: tuple[str, ...] = ("calls", "imports", "extends")


@dataclass(frozen=True)
class ImpactResult:
    """Result of bounded Reverse BFS starting from modified symbol IDs."""

    impacted_depths: dict[str, int]
    impacted_files: set[str]


def reverse_bfs(
    store: GraphStore,
    seed_symbol_ids: Iterable[str],
    max_depth: int = 3,
    edge_kinds: tuple[str, ...] = DEFAULT_IMPACT_EDGE_KINDS,
) -> ImpactResult:
    """Walk incoming reference edges backward up to max_depth hops.

    Tracks visited symbols at enqueue time so cycles always terminate, seeds
    are excluded from impacted_depths, and each caller records its shortest
    hop distance.
    """
    if max_depth <= 0:
        return ImpactResult(impacted_depths={}, impacted_files=set())

    seeds = set(seed_symbol_ids)
    allowed_kinds = set(edge_kinds)
    visited = set(seeds)
    queue: deque[tuple[str, int]] = deque((sid, 0) for sid in seeds)

    impacted_depths: dict[str, int] = {}
    impacted_files: set[str] = set()

    while queue:
        current_id, depth = queue.popleft()
        if depth >= max_depth:
            continue

        for edge in store.get_incoming_edges(current_id):
            if edge.kind not in allowed_kinds:
                continue

            caller_id = edge.source_id
            if caller_id in visited:
                continue

            visited.add(caller_id)
            next_depth = depth + 1
            impacted_depths[caller_id] = next_depth

            node = store.get_symbol(caller_id)
            if node is not None:
                impacted_files.add(node.file_path)

            if next_depth < max_depth:
                queue.append((caller_id, next_depth))

    return ImpactResult(
        impacted_depths=impacted_depths,
        impacted_files=impacted_files,
    )


def compute_average_confidence(
    store: GraphStore,
    file_paths: Iterable[str],
) -> float:
    """Return mean ReferenceEdge.confidence across edges touching file_paths.

    Deduplicates edges via a set so internal and cross-file edges between
    queried files are counted once. Returns 1.0 when no edges exist.
    """
    seen_edges: set[ReferenceEdge] = set()
    for file_path in file_paths:
        for symbol in store.get_file_symbols(file_path):
            seen_edges.update(store.get_incoming_edges(symbol.id))
            seen_edges.update(store.get_outgoing_edges(symbol.id))

    if not seen_edges:
        return 1.0
    return sum(edge.confidence for edge in seen_edges) / len(seen_edges)
