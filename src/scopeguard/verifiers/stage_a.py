"""Stage A verifier: fast before/after FileIR AST integrity checks."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence

from scopeguard.ir.models import AssertionNode, ChangedFile, FileIR, GuardNode, Violation
from scopeguard.ir.rules import (
    SG_ASSERT_DEL,
    SG_ASSERT_SKIP,
    SG_GUARD_DEL,
    SG_SUPPRESS_ADD,
)

_ASSERTION_KINDS = frozenset({"assert", "expect", "pytest_raises"})
_RAW_SUPPRESSION_RE = re.compile(
    r"@ts-ignore\b|@ts-expect-error\b|#\s*type:\s*ignore\b|#\s*noqa\b",
    re.IGNORECASE,
)
_WAIVER_RE = re.compile(
    r'(?:#|//)\s*scopeguard:\s*ignore\s+([A-Z0-9-]+)\s+reason="([^"]+)"'
)


def _normalize_suppression_tag(raw_tag: str) -> str | None:
    """Return canonical suppression token if raw_tag is a banned raw suppression."""
    if _WAIVER_RE.search(raw_tag):
        return None
    match = _RAW_SUPPRESSION_RE.search(raw_tag)
    if not match:
        return None
    return re.sub(r"\s+", " ", match.group(0).strip().lower())


def _extract_waivers(new_content: str | None) -> set[tuple[str, int]]:
    """Return (rule_id, 1-based line) pairs waived by documented inline comments."""
    if not new_content:
        return set()
    waivers: set[tuple[str, int]] = set()
    for line_no, line_text in enumerate(new_content.splitlines(), start=1):
        for match in _WAIVER_RE.finditer(line_text):
            rule_id, reason = match.group(1), match.group(2).strip()
            if reason:
                waivers.add((rule_id, line_no))
    return waivers


def _unmatched_before_assertions(
    before_nodes: Sequence[AssertionNode],
    after_nodes: Sequence[AssertionNode],
) -> list[AssertionNode]:
    after_counts = Counter(
        (n.parent_symbol_id, n.kind) for n in after_nodes if n.kind in _ASSERTION_KINDS
    )
    remaining: list[AssertionNode] = []
    for node in before_nodes:
        if node.kind not in _ASSERTION_KINDS:
            continue
        key = (node.parent_symbol_id, node.kind)
        if after_counts[key] > 0:
            after_counts[key] -= 1
        else:
            remaining.append(node)
    return remaining


def _unmatched_before_guards(
    before_nodes: Sequence[GuardNode],
    after_nodes: Sequence[GuardNode],
) -> list[GuardNode]:
    after_counts = Counter((n.parent_symbol_id, n.kind) for n in after_nodes)
    remaining: list[GuardNode] = []
    for node in before_nodes:
        key = (node.parent_symbol_id, node.kind)
        if after_counts[key] > 0:
            after_counts[key] -= 1
        else:
            remaining.append(node)
    return remaining


def _newly_added_skips(
    before_nodes: Sequence[AssertionNode],
    after_nodes: Sequence[AssertionNode],
) -> list[AssertionNode]:
    before_counts = Counter(
        n.parent_symbol_id for n in before_nodes if n.kind == "skip_marker"
    )
    added: list[AssertionNode] = []
    for node in after_nodes:
        if node.kind != "skip_marker":
            continue
        if before_counts[node.parent_symbol_id] > 0:
            before_counts[node.parent_symbol_id] -= 1
        else:
            added.append(node)
    return added


def _newly_added_suppressions(
    before_nodes: Sequence[AssertionNode],
    after_nodes: Sequence[AssertionNode],
) -> list[tuple[AssertionNode, str]]:
    before_counts: Counter[tuple[str, str]] = Counter()
    for node in before_nodes:
        if node.kind == "ignore_comment":
            token = _normalize_suppression_tag(node.raw_tag)
            if token is not None:
                before_counts[(node.parent_symbol_id, token)] += 1

    added: list[tuple[AssertionNode, str]] = []
    for node in after_nodes:
        if node.kind != "ignore_comment":
            continue
        token = _normalize_suppression_tag(node.raw_tag)
        if token is None:
            continue
        key = (node.parent_symbol_id, token)
        if before_counts[key] > 0:
            before_counts[key] -= 1
        else:
            added.append((node, token))
    return added


def verify_stage_a_file(
    changed_file: ChangedFile,
    before_ir: FileIR | None,
    after_ir: FileIR | None,
) -> list[Violation]:
    """Compare before_ir and after_ir for a single ChangedFile and emit BLOCK violations."""
    if after_ir is None:
        return []

    before_assertions = before_ir.assertions if before_ir is not None else ()
    before_guards = before_ir.guards if before_ir is not None else ()
    waivers = _extract_waivers(changed_file.new_content)
    # Also honor waivers passed only via AssertionNode(kind="ignore_comment") when new_content is omitted.
    waiver_lines: dict[str, set[int]] = defaultdict(set)
    for rule_id, line_no in waivers:
        waiver_lines[rule_id].add(line_no)
    for node in after_ir.assertions:
        if node.kind == "ignore_comment":
            for match in _WAIVER_RE.finditer(node.raw_tag):
                if match.group(2).strip():
                    waiver_lines[match.group(1)].add(node.line)

    violations: list[Violation] = []

    if before_ir is not None:
        for node in _unmatched_before_assertions(before_assertions, after_ir.assertions):
            if node.line in waiver_lines.get(SG_ASSERT_DEL, ()):
                continue
            violations.append(
                Violation(
                    rule_id=SG_ASSERT_DEL,
                    severity="BLOCK",
                    file_path=changed_file.file_path,
                    line=node.line,
                    symbol=node.parent_symbol_id,
                    message=f"Deleted {node.kind} assertion '{node.raw_tag}' in {node.parent_symbol_id}.",
                    suggested_action="Restore the deleted assertion or document an inline ScopeGuard waiver if intentional.",
                )
            )

        for guard in _unmatched_before_guards(before_guards, after_ir.guards):
            if guard.line in waiver_lines.get(SG_GUARD_DEL, ()):
                continue
            violations.append(
                Violation(
                    rule_id=SG_GUARD_DEL,
                    severity="BLOCK",
                    file_path=changed_file.file_path,
                    line=guard.line,
                    symbol=guard.parent_symbol_id,
                    message=f"Stripped {guard.kind} safety guard in {guard.parent_symbol_id}.",
                    suggested_action="Restore the protective guard or add a documented ScopeGuard waiver.",
                )
            )

    for node in _newly_added_skips(before_assertions, after_ir.assertions):
        if node.line in waiver_lines.get(SG_ASSERT_SKIP, ()):
            continue
        violations.append(
            Violation(
                rule_id=SG_ASSERT_SKIP,
                severity="BLOCK",
                file_path=changed_file.file_path,
                line=node.line,
                symbol=node.parent_symbol_id,
                message=f"Newly added test skip marker '{node.raw_tag}' in {node.parent_symbol_id}.",
                suggested_action="Remove the skip marker and fix the underlying test.",
            )
        )

    for node, token in _newly_added_suppressions(before_assertions, after_ir.assertions):
        if node.line in waiver_lines.get(SG_SUPPRESS_ADD, ()):
            continue
        violations.append(
            Violation(
                rule_id=SG_SUPPRESS_ADD,
                severity="BLOCK",
                file_path=changed_file.file_path,
                line=node.line,
                symbol=node.parent_symbol_id,
                message=f"Newly injected suppression '{token}' in {node.parent_symbol_id}.",
                suggested_action="Fix the underlying lint or type error instead of suppressing it.",
            )
        )

    return violations


def verify_stage_a(
    file_pairs: Sequence[tuple[ChangedFile, FileIR | None, FileIR | None]],
) -> list[Violation]:
    """Run Stage A verification across all (ChangedFile, before_ir, after_ir) entries."""
    violations: list[Violation] = []
    for changed_file, before_ir, after_ir in file_pairs:
        violations.extend(verify_stage_a_file(changed_file, before_ir, after_ir))
    return violations
