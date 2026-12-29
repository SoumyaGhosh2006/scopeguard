"""Incremental in-memory code graph store for ScopeGuard."""

from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath

from scopeguard.ir.models import (
    EdgeKind,
    FileIR,
    ReferenceEdge,
    SymbolKind,
    SymbolNode,
)

NODE_KINDS: tuple[SymbolKind, ...] = (
    "repository",
    "package",
    "file",
    "text_file",
    "class",
    "function",
)
EDGE_KINDS: tuple[EdgeKind, ...] = ("contains", "calls", "imports", "extends")


def _normalize_path(file_path: str) -> str:
    """Normalize a repo-relative path to POSIX format without leading './'."""
    return PurePosixPath(file_path.replace("\\", "/")).as_posix()


class GraphStore:
    """Incremental dependency graph with O(delta V + delta E) file patching."""

    def __init__(self) -> None:
        self.nodes: dict[str, SymbolNode] = {}
        self._forward_adj: dict[str, set[ReferenceEdge]] = defaultdict(set)
        self._reverse_adj: dict[str, set[ReferenceEdge]] = defaultdict(set)
        self._file_symbols: dict[str, set[str]] = defaultdict(set)
        self._file_edges: dict[str, set[ReferenceEdge]] = defaultdict(set)

    def get_node(self, symbol_id: str) -> SymbolNode | None:
        """Return a SymbolNode by ID, or None if not present."""
        return self.nodes.get(symbol_id)

    def nodes_by_kind(self, kind: SymbolKind) -> list[SymbolNode]:
        """Return all SymbolNodes matching the given kind."""
        return [node for node in self.nodes.values() if node.kind == kind]

    def outgoing_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        """Return outgoing edges from symbol_id, optionally filtered by kind."""
        edges = self._forward_adj.get(symbol_id, ())
        return tuple(edge for edge in edges if kind is None or edge.kind == kind)

    def incoming_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        """Return incoming edges targeting symbol_id, optionally filtered by kind."""
        edges = self._reverse_adj.get(symbol_id, ())
        return tuple(edge for edge in edges if kind is None or edge.kind == kind)

    def remove_file(self, file_path: str) -> None:
        """Remove all nodes and edges owned by file_path in O(|V_file| + |E_file|)."""
        norm_path = _normalize_path(file_path)

        for sym_id in self._file_symbols.pop(norm_path, ()):
            self.nodes.pop(sym_id, None)

        for edge in self._file_edges.pop(norm_path, ()):
            fwd = self._forward_adj.get(edge.source_id)
            if fwd is not None:
                fwd.discard(edge)
                if not fwd:
                    del self._forward_adj[edge.source_id]

            rev = self._reverse_adj.get(edge.target_id)
            if rev is not None:
                rev.discard(edge)
                if not rev:
                    del self._reverse_adj[edge.target_id]

    def update_file(self, file_ir: FileIR) -> None:
        """Replace a single file's subgraph in O(delta V + delta E)."""
        norm_path = _normalize_path(file_ir.file_path)
        self.remove_file(norm_path)

        sym_ids = self._file_symbols[norm_path]
        for symbol in file_ir.symbols:
            self.nodes[symbol.id] = symbol
            sym_ids.add(symbol.id)

        file_edges = self._file_edges[norm_path]
        for edge in file_ir.edges:
            file_edges.add(edge)
            self._forward_adj[edge.source_id].add(edge)
            self._reverse_adj[edge.target_id].add(edge)

    def update_files(self, file_irs: list[FileIR]) -> None:
        """Incrementally patch all given FileIR entries into the graph."""
        for file_ir in file_irs:
            self.update_file(file_ir)
