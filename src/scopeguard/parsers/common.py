"""Shared pure helpers for Tree-sitter language frontends."""

from __future__ import annotations

import hashlib
from typing import Any


def format_symbol_id(file_path: str, scope: str, name: str) -> str:
    """Format a canonical SymbolNode.id as posix_filepath::scope::name."""
    return f"{file_path}::{scope}::{name}"


def compute_signature_hash(params: str, return_type: str | None = None) -> str:
    """Return a deterministic SHA-256 prefix over normalized signature text."""
    norm_params = " ".join(params.split())
    norm_return = " ".join((return_type or "").split())
    payload = f"{norm_params}->{norm_return}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def measure_max_nesting(node: Any, nesting_types: frozenset[str]) -> int:
    """Compute maximum nesting depth inside a function/method AST node."""
    max_depth = 0

    def _walk(current: Any, depth: int) -> None:
        nonlocal max_depth
        for child in current.children:
            next_depth = depth + 1 if child.type in nesting_types else depth
            if next_depth > max_depth:
                max_depth = next_depth
            _walk(child, next_depth)

    _walk(node, 0)
    return max_depth
