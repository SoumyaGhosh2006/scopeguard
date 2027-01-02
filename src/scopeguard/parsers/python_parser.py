"""Python Tree-sitter frontend translating .py source into frozen FileIR."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser, Query, QueryCursor

from scopeguard.ir import (
    AssertionNode,
    FileIR,
    GuardKind,
    GuardNode,
    ReferenceEdge,
    SymbolNode,
    normalize_repo_path,
)
from scopeguard.parsers.common import (
    compute_signature_hash,
    format_symbol_id,
    measure_max_nesting,
)

_PY_LANGUAGE = Language(tspython.language())

_PY_NESTING_TYPES = frozenset(
    {
        "if_statement",
        "for_statement",
        "async_for_statement",
        "while_statement",
        "with_statement",
        "async_with_statement",
        "try_statement",
        "match_statement",
    }
)

_AUTH_RE = re.compile(
    r"\b(auth|token|user|role|permission|is_authenticated|is_admin|current_user)\b",
    re.IGNORECASE,
)
_TYPE_GUARD_RE = re.compile(r"\b(isinstance|issubclass)\s*\(")
_NULL_CHECK_RE = re.compile(r"\b(is\s+not\s+None|is\s+None)\b|[!=]=\s*None\b")
_VALIDATION_CALL_RE = re.compile(r"\b(len|valid|validate|schema|match)\b", re.IGNORECASE)

_SKIP_DECORATOR_RE = re.compile(
    r"\b(pytest\.mark\.(skip|skipif|xfail)|unittest\.(skip|skipIf|skipUnless))\b"
)
_SUPPRESS_COMMENT_RE = re.compile(
    r"#\s*(type:\s*ignore|noqa|pylint:\s*disable|pragma:\s*no\s+cover|mypy:\s*ignore)\b",
    re.IGNORECASE,
)
_SCOPEGUARD_WAIVER_RE = re.compile(r"#\s*scopeguard:\s*ignore\b", re.IGNORECASE)

_GUARD_QUERY = Query(
    _PY_LANGUAGE,
    """
    (if_statement) @if_stmt
    (try_statement) @try_stmt
    """,
)

_ASSERTION_QUERY = Query(
    _PY_LANGUAGE,
    """
    (assert_statement) @assert_stmt
    (call) @call_expr
    (decorator) @decorator
    (comment) @comment
    """,
)


def _node_text(node: Node | None, source_bytes: bytes) -> str:
    if node is None:
        return ""
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _first_line(text: str, limit: int = 80) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line[:limit]


def _classify_if_guard(node: Node, source_bytes: bytes) -> GuardKind | None:
    cond_text = _node_text(node.child_by_field_name("condition"), source_bytes)
    conseq_text = _node_text(node.child_by_field_name("consequence"), source_bytes)

    if _AUTH_RE.search(cond_text):
        return "auth_check"
    if _TYPE_GUARD_RE.search(cond_text):
        return "type_guard"
    if _NULL_CHECK_RE.search(cond_text):
        return "null_check"
    if re.search(r"\braise\b", conseq_text) or _VALIDATION_CALL_RE.search(cond_text):
        return "validation"
    return None


def _parent_symbol_id(
    byte_offset: int,
    spans: list[tuple[int, int, str]],
    default_id: str,
) -> str:
    """Return innermost enclosing symbol ID covering byte_offset."""
    best_id = default_id
    best_size: int | None = None
    for start_b, end_b, sym_id in spans:
        if start_b <= byte_offset <= end_b:
            size = end_b - start_b
            if best_size is None or size < best_size:
                best_size = size
                best_id = sym_id
    return best_id


def parse_python_file(file_path: str, source: str, blob_sha: str) -> FileIR:
    """Parse Python source text into a frozen Unified IR FileIR container."""
    norm_path = normalize_repo_path(file_path)
    source_bytes = source.encode("utf-8")
    parser = Parser(_PY_LANGUAGE)
    tree = parser.parse(source_bytes)
    root = tree.root_node

    file_name = Path(norm_path).name
    file_sym_id = format_symbol_id(norm_path, "file", file_name)
    total_lines = len(source.splitlines()) or 1

    symbols: list[SymbolNode] = [
        SymbolNode(
            id=file_sym_id,
            name=file_name,
            kind="file",
            file_path=norm_path,
            start_line=1,
            end_line=total_lines,
            loc=total_lines,
            max_nesting=0,
            is_public=not file_name.startswith("_"),
            signature_hash=compute_signature_hash(norm_path, "module"),
        )
    ]
    edges: list[ReferenceEdge] = []
    spans: list[tuple[int, int, str]] = []
    class_id_by_name: dict[str, str] = {}
    pending_extends: list[tuple[str, list[str]]] = []

    def _visit(
        node: Node,
        scope_names: list[str],
        parent_id: str,
        span_start_byte: int | None = None,
    ) -> None:
        if node.type == "decorated_definition":
            for child in node.children:
                if child.type in ("class_definition", "function_definition"):
                    _visit(child, scope_names, parent_id, span_start_byte=node.start_byte)
            return

        if node.type == "class_definition":
            name_node = node.child_by_field_name("name")
            name = _node_text(name_node, source_bytes) or "<anonymous>"
            scope = ".".join(scope_names) if scope_names else "module"
            sym_id = format_symbol_id(norm_path, scope, name)
            bases_node = node.child_by_field_name("superclasses")
            bases_text = _node_text(bases_node, source_bytes)

            base_names: list[str] = []
            if bases_node is not None:
                for base_child in bases_node.named_children:
                    if base_child.type == "identifier":
                        base_names.append(_node_text(base_child, source_bytes))

            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            symbols.append(
                SymbolNode(
                    id=sym_id,
                    name=name,
                    kind="class",
                    file_path=norm_path,
                    start_line=start_line,
                    end_line=end_line,
                    loc=end_line - start_line + 1,
                    max_nesting=0,
                    is_public=not name.startswith("_"),
                    signature_hash=compute_signature_hash(bases_text, "class"),
                )
            )
            edges.append(
                ReferenceEdge(
                    source_id=parent_id,
                    target_id=sym_id,
                    kind="contains",
                    confidence=1.0,
                )
            )
            span_start = span_start_byte if span_start_byte is not None else node.start_byte
            spans.append((span_start, node.end_byte, sym_id))
            class_id_by_name.setdefault(name, sym_id)
            if base_names:
                pending_extends.append((sym_id, base_names))

            body = node.child_by_field_name("body")
            if body is not None:
                next_scope = [*scope_names, name]
                for child in body.children:
                    _visit(child, next_scope, sym_id)
            return

        if node.type == "function_definition":
            name_node = node.child_by_field_name("name")
            name = _node_text(name_node, source_bytes) or "<anonymous>"
            scope = ".".join(scope_names) if scope_names else "module"
            sym_id = format_symbol_id(norm_path, scope, name)
            params_text = _node_text(node.child_by_field_name("parameters"), source_bytes)
            ret_text = _node_text(node.child_by_field_name("return_type"), source_bytes)

            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            symbols.append(
                SymbolNode(
                    id=sym_id,
                    name=name,
                    kind="function",
                    file_path=norm_path,
                    start_line=start_line,
                    end_line=end_line,
                    loc=end_line - start_line + 1,
                    max_nesting=measure_max_nesting(node, _PY_NESTING_TYPES),
                    is_public=not name.startswith("_"),
                    signature_hash=compute_signature_hash(params_text, ret_text),
                )
            )
            edges.append(
                ReferenceEdge(
                    source_id=parent_id,
                    target_id=sym_id,
                    kind="contains",
                    confidence=1.0,
                )
            )
            span_start = span_start_byte if span_start_byte is not None else node.start_byte
            spans.append((span_start, node.end_byte, sym_id))

            body = node.child_by_field_name("body")
            if body is not None:
                next_scope = [*scope_names, name]
                for child in body.children:
                    _visit(child, next_scope, sym_id)
            return

        for child in node.children:
            _visit(child, scope_names, parent_id)

    _visit(root, [], file_sym_id)

    for class_id, base_names in pending_extends:
        for base_name in base_names:
            target_id = class_id_by_name.get(base_name)
            if target_id is not None and target_id != class_id:
                edges.append(
                    ReferenceEdge(
                        source_id=class_id,
                        target_id=target_id,
                        kind="extends",
                        confidence=1.0,
                    )
                )

    guards: list[GuardNode] = []
    guard_captures = QueryCursor(_GUARD_QUERY).captures(root)
    for node in guard_captures.get("try_stmt", ()):
        guards.append(
            GuardNode(
                file_path=norm_path,
                parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                kind="try_except",
                line=node.start_point[0] + 1,
            )
        )
    for node in guard_captures.get("if_stmt", ()):
        guard_kind = _classify_if_guard(node, source_bytes)
        if guard_kind is not None:
            guards.append(
                GuardNode(
                    file_path=norm_path,
                    parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                    kind=guard_kind,
                    line=node.start_point[0] + 1,
                )
            )

    assertions: list[AssertionNode] = []
    assertion_captures = QueryCursor(_ASSERTION_QUERY).captures(root)
    for node in assertion_captures.get("assert_stmt", ()):
        assertions.append(
            AssertionNode(
                file_path=norm_path,
                parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                kind="assert",
                line=node.start_point[0] + 1,
                raw_tag=_first_line(_node_text(node, source_bytes)),
            )
        )
    for node in assertion_captures.get("call_expr", ()):
        fn_text = _node_text(node.child_by_field_name("function"), source_bytes)
        if fn_text == "pytest.raises" or fn_text.endswith(".assertRaises"):
            assertions.append(
                AssertionNode(
                    file_path=norm_path,
                    parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                    kind="pytest_raises",
                    line=node.start_point[0] + 1,
                    raw_tag=_first_line(_node_text(node, source_bytes)),
                )
            )
    for node in assertion_captures.get("decorator", ()):
        dec_text = _node_text(node, source_bytes)
        if _SKIP_DECORATOR_RE.search(dec_text):
            assertions.append(
                AssertionNode(
                    file_path=norm_path,
                    parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                    kind="skip_marker",
                    line=node.start_point[0] + 1,
                    raw_tag=_first_line(dec_text),
                )
            )
    for node in assertion_captures.get("comment", ()):
        comment_text = _node_text(node, source_bytes)
        # Keep ScopeGuard's own reasoned waivers separate from linter suppressions.
        if _SCOPEGUARD_WAIVER_RE.search(comment_text):
            continue
        if _SUPPRESS_COMMENT_RE.search(comment_text):
            assertions.append(
                AssertionNode(
                    file_path=norm_path,
                    parent_symbol_id=_parent_symbol_id(node.start_byte, spans, file_sym_id),
                    kind="ignore_comment",
                    line=node.start_point[0] + 1,
                    raw_tag=_first_line(comment_text),
                )
            )

    guards.sort(key=lambda g: (g.line, g.parent_symbol_id, g.kind))
    assertions.sort(key=lambda a: (a.line, a.parent_symbol_id, a.kind, a.raw_tag))

    return FileIR(
        file_path=norm_path,
        blob_sha=blob_sha,
        language="python",
        symbols=tuple(symbols),
        edges=tuple(edges),
        guards=tuple(guards),
        assertions=tuple(assertions),
    )
