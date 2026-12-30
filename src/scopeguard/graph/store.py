"""Incremental in-memory code graph store for ScopeGuard."""

from __future__ import annotations

from collections import defaultdict

from scopeguard.ir.models import (
    EdgeKind,
    FileIR,
    ReferenceEdge,
    SymbolKind,
    SymbolNode,
)
from scopeguard.ir.paths import normalize_repo_path

NODE_KINDS: tuple[SymbolKind, ...] = (
    "repository",
    "package",
    "file",
    "text_file",
    "class",
    "function",
)
EDGE_KINDS: tuple[EdgeKind, ...] = ("contains", "calls", "imports", "extends")


class GraphStore:
    """Incremental dependency graph with O(delta V + delta E) file patching."""

    def __init__(self) -> None:
        self.nodes: dict[str, SymbolNode] = {}
        self._outgoing: dict[str, set[ReferenceEdge]] = defaultdict(set)
        self._incoming: dict[str, set[ReferenceEdge]] = defaultdict(set)
        self._file_to_symbols: dict[str, set[str]] = defaultdict(set)
        self._file_to_edges: dict[str, set[ReferenceEdge]] = defaultdict(set)

    def get_symbol(self, symbol_id: str) -> SymbolNode | None:
        """Return a SymbolNode by ID, or None if not present."""
        return self.nodes.get(symbol_id)

    def all_symbol_ids(self) -> set[str]:
        """Return a copy of all symbol IDs currently in the graph."""
        return set(self.nodes.keys())

    def get_file_symbols(self, file_path: str) -> tuple[SymbolNode, ...]:
        """Return all SymbolNodes belonging to file_path."""
        norm_path = normalize_repo_path(file_path)
        return tuple(
            self.nodes[sid]
            for sid in self._file_to_symbols.get(norm_path, ())
            if sid in self.nodes
        )

    def get_outgoing_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        """Return outgoing edges from symbol_id, optionally filtered by kind."""
        edges = self._outgoing.get(symbol_id, ())
        return tuple(edge for edge in edges if kind is None or edge.kind == kind)

    def get_incoming_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        """Return incoming edges targeting symbol_id, optionally filtered by kind."""
        edges = self._incoming.get(symbol_id, ())
        return tuple(edge for edge in edges if kind is None or edge.kind == kind)

    def add_file_ir(self, file_ir: FileIR) -> None:
        """Insert a FileIR's symbols and edges into the graph."""
        norm_path = normalize_repo_path(file_ir.file_path)

        sym_ids = self._file_to_symbols[norm_path]
        for symbol in file_ir.symbols:
            self.nodes[symbol.id] = symbol
            sym_ids.add(symbol.id)

        file_edges = self._file_to_edges[norm_path]
        for edge in file_ir.edges:
            file_edges.add(edge)
            self._outgoing[edge.source_id].add(edge)
            self._incoming[edge.target_id].add(edge)

    def remove_file(self, file_path: str) -> None:
        """Remove all nodes and edges owned by file_path in O(|V_file| + |E_file|)."""
        norm_path = normalize_repo_path(file_path)

        for sym_id in self._file_to_symbols.pop(norm_path, ()):
            self.nodes.pop(sym_id, None)

        for edge in self._file_to_edges.pop(norm_path, ()):
            fwd = self._outgoing.get(edge.source_id)
            if fwd is not None:
                fwd.discard(edge)
                if not fwd:
                    del self._outgoing[edge.source_id]

            rev = self._incoming.get(edge.target_id)
            if rev is not None:
                rev.discard(edge)
                if not rev:
                    del self._incoming[edge.target_id]

    def patch_file_ir(self, file_ir: FileIR) -> None:
        """Atomically replace a single file's subgraph in O(delta V + delta E)."""
        self.remove_file(file_ir.file_path)
        self.add_file_ir(file_ir)
