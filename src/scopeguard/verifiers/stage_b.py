"""Stage B verifier: structural bloat and dead helper checks."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from scopeguard.ir.models import AssertionNode, ChangedFile, FileIR, SymbolNode, Violation
from scopeguard.ir.rules import (
    RULE_REGISTRY,
    SG_BLOAT_COMPLEXITY,
    SG_DEAD_HELPER,
)

_WAIVER_RE = re.compile(
    r'(?:#|//)\s*scopeguard:\s*ignore\s+([A-Z0-9-]+)\s+reason="([^"]+)"'
)


@dataclass(frozen=True)
class StageBThresholds:
    """Configurable thresholds for Stage B structural bloat checks."""

    bloat_min_loc: int = 40
    bloat_nesting_delta: int = 2
    bloat_abs_nesting: int = 5


def _extract_waiver_lines(
    new_content: str | None,
    assertions: Sequence[AssertionNode],
) -> dict[str, set[int]]:
    """Return mapping of rule_id -> 1-based line numbers with reasoned waivers."""
    waiver_lines: dict[str, set[int]] = defaultdict(set)
    if new_content:
        for line_no, line_text in enumerate(new_content.splitlines(), start=1):
            for match in _WAIVER_RE.finditer(line_text):
                rule_id, reason = match.group(1), match.group(2).strip()
                if reason:
                    waiver_lines[rule_id].add(line_no)

    for node in assertions:
        if node.kind == "ignore_comment":
            for match in _WAIVER_RE.finditer(node.raw_tag):
                rule_id, reason = match.group(1), match.group(2).strip()
                if reason:
                    waiver_lines[rule_id].add(node.line)

    return waiver_lines


def _is_symbol_waived(
    symbol: SymbolNode,
    rule_id: str,
    waiver_lines: dict[str, set[int]],
) -> bool:
    """Return True if rule_id is waived on or directly above the symbol."""
    lines = waiver_lines.get(rule_id)
    if not lines:
        return False
    return any(
        line_no == symbol.start_line - 1
        or symbol.start_line <= line_no <= symbol.end_line
        for line_no in lines
    )


def _has_incoming_call_edge(
    symbol_id: str,
    after_ir: FileIR,
    graph: Any | None,
) -> bool:
    """Return True if symbol_id has at least one external incoming 'calls' edge."""
    if graph is not None:
        for method_name in ("get_incoming_edges", "incoming_edges"):
            getter = getattr(graph, method_name, None)
            if callable(getter):
                edges = getter(symbol_id, kind="calls")
                return any(
                    edge.kind == "calls" and edge.source_id != symbol_id
                    for edge in edges
                )
        if hasattr(graph, "reverse_bfs"):
            callers = graph.reverse_bfs([symbol_id], max_hops=1)
            return any(caller_id != symbol_id for caller_id in callers)

    return any(
        edge.kind == "calls"
        and edge.target_id == symbol_id
        and edge.source_id != symbol_id
        for edge in after_ir.edges
    )


def verify_stage_b_file(
    changed_file: ChangedFile,
    before_ir: FileIR | None,
    after_ir: FileIR | None,
    graph: Any | None = None,
    thresholds: StageBThresholds | None = None,
) -> list[Violation]:
    """Run Stage B structural bloat and dead-helper checks on a single file."""
    if after_ir is None:
        return []

    cfg = thresholds or StageBThresholds()
    before_funcs: dict[str, SymbolNode] = (
        {
            sym.id: sym
            for sym in before_ir.symbols
            if sym.kind == "function"
        }
        if before_ir is not None
        else {}
    )
    waiver_lines = _extract_waiver_lines(changed_file.new_content, after_ir.assertions)
    violations: list[Violation] = []

    bloat_severity = RULE_REGISTRY[SG_BLOAT_COMPLEXITY].default_severity
    dead_severity = RULE_REGISTRY[SG_DEAD_HELPER].default_severity

    for sym in after_ir.symbols:
        if sym.kind != "function":
            continue

        before_sym = before_funcs.get(sym.id)
        is_new_func = before_sym is None

        # 1. SG-BLOAT-COMPLEXITY
        before_loc = before_sym.loc if before_sym is not None else 0
        before_nesting = before_sym.max_nesting if before_sym is not None else 0
        net_added_loc = sym.loc - before_loc
        nesting_delta = sym.max_nesting - before_nesting

        if (
            net_added_loc >= cfg.bloat_min_loc
            and (
                nesting_delta >= cfg.bloat_nesting_delta
                or sym.max_nesting >= cfg.bloat_abs_nesting
            )
            and not _is_symbol_waived(sym, SG_BLOAT_COMPLEXITY, waiver_lines)
        ):
            violations.append(
                Violation(
                    rule_id=SG_BLOAT_COMPLEXITY,
                    severity=bloat_severity,
                    file_path=changed_file.file_path,
                    line=sym.start_line,
                    symbol=sym.id,
                    message=(
                        f"Function '{sym.name}' added {net_added_loc} net LOC with "
                        f"nesting delta +{nesting_delta} (max_nesting={sym.max_nesting})."
                    ),
                    suggested_action=(
                        "Simplify control flow with early returns or keep the edit minimal "
                        "instead of introducing deeply nested logic."
                    ),
                )
            )

        # 2. SG-DEAD-HELPER
        if (
            is_new_func
            and not sym.is_public
            and not _has_incoming_call_edge(sym.id, after_ir, graph)
            and not _is_symbol_waived(sym, SG_DEAD_HELPER, waiver_lines)
        ):
            violations.append(
                Violation(
                    rule_id=SG_DEAD_HELPER,
                    severity=dead_severity,
                    file_path=changed_file.file_path,
                    line=sym.start_line,
                    symbol=sym.id,
                    message=(
                        f"Newly added private helper '{sym.name}' has zero incoming "
                        "call references in the updated graph."
                    ),
                    suggested_action=(
                        "Remove the unused helper or wire it into an active call path."
                    ),
                )
            )

    return violations


def verify_stage_b(
    file_pairs: Sequence[tuple[ChangedFile, FileIR | None, FileIR | None]],
    graph: Any | None = None,
    thresholds: StageBThresholds | None = None,
) -> list[Violation]:
    """Run Stage B verification across all (ChangedFile, before_ir, after_ir) entries."""
    violations: list[Violation] = []
    for changed_file, before_ir, after_ir in file_pairs:
        violations.extend(
            verify_stage_b_file(
                changed_file,
                before_ir,
                after_ir,
                graph=graph,
                thresholds=thresholds,
            )
        )
    return violations
