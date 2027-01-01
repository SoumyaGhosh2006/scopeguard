"""Converging Power-Iteration PageRank and bounded Top-K heapq helpers."""

from __future__ import annotations

import heapq
from collections.abc import Iterable
from typing import Any

from scopeguard.graph.store import GraphStore
from scopeguard.graph.traversal import DEFAULT_IMPACT_EDGE_KINDS
from scopeguard.ir.models import Violation


class _ReverseOrder:
    """Invert ordering so a min-heap evicts larger tie keys first."""

    __slots__ = ("value",)

    def __init__(self, value: Any) -> None:
        self.value = value

    def __lt__(self, other: _ReverseOrder) -> bool:
        return other.value < self.value


def compute_pagerank(
    store: GraphStore,
    damping: float = 0.85,
    epsilon: float = 1e-6,
    max_iter: int = 50,
    edge_kinds: tuple[str, ...] = DEFAULT_IMPACT_EDGE_KINDS,
) -> dict[str, float]:
    """Compute converging PageRank over registered nodes using Power Iteration.

    Redistributes dangling-node rank mass uniformly across all nodes so total
    probability mass remains normalized at ~1.0. Stops early once the L1 delta
    drops below epsilon or after max_iter iterations.
    """
    nodes = sorted(store.all_symbol_ids())
    n = len(nodes)
    if n == 0:
        return {}

    node_set = set(nodes)
    allowed_kinds = set(edge_kinds)
    outgoing: dict[str, list[str]] = {}
    dangling: list[str] = []

    for nid in nodes:
        targets = sorted(
            {
                edge.target_id
                for edge in store.get_outgoing_edges(nid)
                if edge.kind in allowed_kinds and edge.target_id in node_set
            }
        )
        outgoing[nid] = targets
        if not targets:
            dangling.append(nid)

    ranks = {nid: 1.0 / n for nid in nodes}
    base = (1.0 - damping) / n

    for _ in range(max_iter):
        dangling_sum = sum(ranks[nid] for nid in dangling)
        shared = base + damping * (dangling_sum / n)
        next_ranks = {nid: shared for nid in nodes}

        for src in nodes:
            targets = outgoing[src]
            if not targets:
                continue
            contribution = damping * ranks[src] / len(targets)
            for dst in targets:
                next_ranks[dst] += contribution

        delta = sum(abs(next_ranks[nid] - ranks[nid]) for nid in nodes)
        ranks = next_ranks
        if delta < epsilon:
            break

    return ranks


def top_k_callers(
    caller_ids: Iterable[str],
    scores: dict[str, float],
    k: int = 5,
) -> list[tuple[str, float]]:
    """Return up to k (caller_id, score) pairs via an O(N log K) min-heap.

    Orders results by score descending, then symbol ID ascending.
    """
    if k <= 0:
        return []

    heap: list[tuple[float, _ReverseOrder, str]] = []
    for caller_id in dict.fromkeys(caller_ids):
        score = scores.get(caller_id, 0.0)
        entry = (score, _ReverseOrder(caller_id), caller_id)
        if len(heap) < k:
            heapq.heappush(heap, entry)
        else:
            heapq.heappushpop(heap, entry)

    return sorted(
        ((cid, score) for score, _, cid in heap),
        key=lambda item: (-item[1], item[0]),
    )


def top_k_violations(
    violations: Iterable[Violation],
    k: int = 5,
) -> list[Violation]:
    """Return up to k Violations via an O(N log K) min-heap.

    Ranks BLOCK strictly above WARN with deterministic tie-breaking by
    (file_path, line, rule_id) ascending, never comparing Violation objects.
    """
    if k <= 0:
        return []

    heap: list[tuple[int, _ReverseOrder, int, Violation]] = []
    for idx, violation in enumerate(violations):
        severity_rank = 1 if violation.severity == "BLOCK" else 0
        tie_key = (violation.file_path, violation.line, violation.rule_id)
        entry = (severity_rank, _ReverseOrder(tie_key), idx, violation)
        if len(heap) < k:
            heapq.heappush(heap, entry)
        else:
            heapq.heappushpop(heap, entry)

    return sorted(
        (violation for _, _, _, violation in heap),
        key=lambda v: (0 if v.severity == "BLOCK" else 1, v.file_path, v.line, v.rule_id),
    )
