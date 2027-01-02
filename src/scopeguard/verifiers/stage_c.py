"""Stage C verifier: scope policy, BM25 task drift, and public signature checks."""

from __future__ import annotations

import math
import posixpath
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

from scopeguard.ir.models import AssertionNode, ChangedFile, FileIR, SymbolNode, Violation
from scopeguard.ir.paths import normalize_repo_path
from scopeguard.ir.rules import (
    RULE_REGISTRY,
    SG_PUBLIC_SIG_CHANGE,
    SG_SCOPE_DRIFT,
    SG_SCOPE_POLICY,
)
from scopeguard.verifiers.pipeline import PipelineConfig, StageFilePair

_WAIVER_RE = re.compile(
    r'(?:#|//)\s*scopeguard:\s*ignore\s+([A-Z0-9-]+)\s+reason="([^"]*)"'
)
_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")

_PY_TEST_PREFIX_RE = re.compile(r"^test_(.+)\.py$", re.IGNORECASE)
_PY_TEST_SUFFIX_RE = re.compile(r"^(.+)_test\.py$", re.IGNORECASE)
_JS_TEST_RE = re.compile(
    r"^(.+)\.(?:test|spec)\.(?:ts|tsx|js|jsx)$", re.IGNORECASE
)


def _normalize_path(raw_path: str) -> str:
    """Normalize a repo-relative path to POSIX form without leading './'."""
    try:
        return normalize_repo_path(raw_path)
    except ValueError:
        cleaned = posixpath.normpath(raw_path.strip().replace("\\", "/"))
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        return cleaned


def _normalize_glob(pattern: str) -> str:
    """Normalize a glob pattern to POSIX form without leading './'."""
    cleaned = pattern.strip().replace("\\", "/")
    while "//" in cleaned:
        cleaned = cleaned.replace("//", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.endswith("/") and len(cleaned) > 1:
        cleaned = cleaned.rstrip("/")
    return cleaned


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX glob pattern supporting '**', '*', and '?' into a regex."""
    norm = _normalize_glob(pattern)
    parts: list[str] = ["^"]
    idx = 0
    length = len(norm)

    while idx < length:
        if norm.startswith("**/", idx):
            parts.append("(?:.+/)?")
            idx += 3
        elif norm.startswith("**", idx):
            parts.append(".*")
            idx += 2
        elif norm[idx] == "*":
            parts.append("[^/]*")
            idx += 1
        elif norm[idx] == "?":
            parts.append("[^/]")
            idx += 1
        else:
            parts.append(re.escape(norm[idx]))
            idx += 1

    parts.append("$")
    return re.compile("".join(parts))


def _matches_any_glob(file_path: str, patterns: Sequence[str]) -> bool:
    """Return True if normalized file_path matches any non-empty glob pattern."""
    for raw_pattern in patterns:
        norm_pattern = _normalize_glob(raw_pattern)
        if not norm_pattern:
            continue
        if _glob_to_regex(norm_pattern).match(file_path):
            return True
    return False


def _extract_waiver_lines(
    new_content: str | None,
    assertions: Sequence[AssertionNode],
) -> dict[str, set[int]]:
    """Return mapping of rule_id -> 1-based line numbers with non-empty reasons."""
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


def _is_file_waived(rule_id: str, waiver_lines: dict[str, set[int]]) -> bool:
    """Return True if a file-level rule has at least one valid reasoned waiver."""
    return bool(waiver_lines.get(rule_id))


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


def _extract_test_stem(file_path: str) -> str | None:
    """Return lowercase source stem if file_path is a recognized test file."""
    filename = PurePosixPath(file_path).name
    for pattern in (_PY_TEST_PREFIX_RE, _PY_TEST_SUFFIX_RE, _JS_TEST_RE):
        match = pattern.match(filename)
        if match:
            stem = match.group(1).strip().lower()
            if stem:
                return stem
    return None


def _collect_edited_source_stems(file_pairs: Sequence[StageFilePair]) -> set[str]:
    """Collect lowercase stems of all non-test files in the current diff."""
    stems: set[str] = set()
    for changed_file, _, _ in file_pairs:
        norm_path = _normalize_path(changed_file.file_path)
        if _extract_test_stem(norm_path) is None:
            stem = PurePosixPath(norm_path).stem.strip().lower()
            if stem:
                stems.add(stem)
    return stems


def _tokenize(text: str) -> list[str]:
    """Tokenize text splitting camelCase, PascalCase, snake_case, and path delimiters."""
    if not text:
        return []
    expanded = _CAMEL_BOUNDARY_1.sub(r"\1 \2", text)
    expanded = _CAMEL_BOUNDARY_2.sub(r"\1 \2", expanded)
    raw_parts = _NON_ALNUM_RE.split(expanded)
    return [part.lower() for part in raw_parts if part]


def _build_file_document_tokens(
    changed_file: ChangedFile,
    before_ir: FileIR | None,
    after_ir: FileIR | None,
) -> list[str]:
    """Collect lexical tokens from file path and AST symbol names."""
    tokens = _tokenize(changed_file.file_path)
    if changed_file.old_path:
        tokens.extend(_tokenize(changed_file.old_path))

    ir_source = after_ir if after_ir is not None else before_ir
    if ir_source is not None:
        for sym in ir_source.symbols:
            tokens.extend(_tokenize(sym.name))
    return tokens


def _compute_bm25_scores(
    file_pairs: Sequence[StageFilePair],
    task: str,
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> dict[str, float]:
    """Compute offline Okapi BM25 scores for each changed file against task."""
    query_tokens = list(dict.fromkeys(_tokenize(task)))
    if not query_tokens or not file_pairs:
        return {_normalize_path(cf.file_path): 0.0 for cf, _, _ in file_pairs}

    docs: list[tuple[str, list[str], Counter[str]]] = []
    doc_freq: Counter[str] = Counter()

    for changed_file, before_ir, after_ir in file_pairs:
        norm_path = _normalize_path(changed_file.file_path)
        doc_tokens = _build_file_document_tokens(changed_file, before_ir, after_ir)
        counts = Counter(doc_tokens)
        docs.append((norm_path, doc_tokens, counts))
        for term in query_tokens:
            if counts[term] > 0:
                doc_freq[term] += 1

    num_docs = len(docs)
    total_len = sum(len(doc_tokens) for _, doc_tokens, _ in docs)
    avgdl = total_len / num_docs if num_docs > 0 else 0.0

    scores: dict[str, float] = {}
    for norm_path, doc_tokens, counts in docs:
        doc_len = len(doc_tokens)
        if doc_len == 0 or avgdl == 0.0:
            scores[norm_path] = 0.0
            continue

        score = 0.0
        for term in query_tokens:
            tf = counts[term]
            if tf == 0:
                continue
            df = doc_freq[term]
            idf = math.log(((num_docs - df + 0.5) / (df + 0.5)) + 1.0)
            denom = tf + k1 * (1.0 - b + b * (doc_len / avgdl))
            score += idf * ((tf * (k1 + 1.0)) / denom)
        scores[norm_path] = score

    return scores


def verify_stage_c(
    file_pairs: Sequence[StageFilePair],
    task: str = "",
    config: PipelineConfig | None = None,
    graph: Any | None = None,
    *,
    bm25_scores: Mapping[str, float] | None = None,
) -> list[Violation]:
    """Run Stage C scope alignment checks across all changed files."""
    del graph  # Stage C relies on paths, IR, config, and BM25 lexical alignment.
    if not file_pairs:
        return []

    cfg = config or PipelineConfig()
    violations: list[Violation] = []

    policy_severity = RULE_REGISTRY[SG_SCOPE_POLICY].default_severity
    drift_severity = RULE_REGISTRY[SG_SCOPE_DRIFT].default_severity
    sig_severity = RULE_REGISTRY[SG_PUBLIC_SIG_CHANGE].default_severity

    waivers_by_path: dict[str, dict[str, set[int]]] = {}
    out_of_scope_files: set[str] = set()

    # 1. SG-SCOPE-POLICY
    for changed_file, _, after_ir in file_pairs:
        norm_path = _normalize_path(changed_file.file_path)
        assertions = after_ir.assertions if after_ir is not None else ()
        waiver_lines = _extract_waiver_lines(changed_file.new_content, assertions)
        waivers_by_path[norm_path] = waiver_lines

        denied = bool(cfg.deny_paths) and _matches_any_glob(norm_path, cfg.deny_paths)
        not_allowed = bool(cfg.allow_paths) and not _matches_any_glob(
            norm_path, cfg.allow_paths
        )

        if (denied or not_allowed) and not _is_file_waived(
            SG_SCOPE_POLICY, waiver_lines
        ):
            out_of_scope_files.add(norm_path)
            reason = (
                "matches deny_paths policy"
                if denied
                else "is outside configured allow_paths policy"
            )
            violations.append(
                Violation(
                    rule_id=SG_SCOPE_POLICY,
                    severity=policy_severity,
                    file_path=norm_path,
                    line=1,
                    symbol=norm_path,
                    message=f"Modified path '{norm_path}' {reason}.",
                    suggested_action=(
                        "Revert the out-of-policy file edit or update .scopeguard.toml "
                        "allow_paths/deny_paths if this file is intentionally in scope."
                    ),
                )
            )

    # 2. SG-SCOPE-DRIFT
    has_task = bool(task and task.strip())
    if has_task or bm25_scores is not None:
        if bm25_scores is not None:
            normalized_scores = {
                _normalize_path(path): float(score)
                for path, score in bm25_scores.items()
            }
            scores = {
                _normalize_path(cf.file_path): normalized_scores.get(
                    _normalize_path(cf.file_path), 0.0
                )
                for cf, _, _ in file_pairs
            }
        else:
            scores = _compute_bm25_scores(file_pairs, task)

        edited_source_stems = _collect_edited_source_stems(file_pairs)
        max_score = max(scores.values(), default=0.0)
        drift_cutoff = cfg.bm25_drift_ratio * max_score

        for changed_file, _, _ in file_pairs:
            norm_path = _normalize_path(changed_file.file_path)
            test_stem = _extract_test_stem(norm_path)
            if test_stem is not None and test_stem in edited_source_stems:
                continue

            score = scores.get(norm_path, 0.0)
            is_drifted = score == 0.0 or (max_score > 0.0 and score < drift_cutoff)
            if not is_drifted:
                continue

            waiver_lines = waivers_by_path.get(norm_path, {})
            if _is_file_waived(SG_SCOPE_DRIFT, waiver_lines):
                continue

            out_of_scope_files.add(norm_path)
            violations.append(
                Violation(
                    rule_id=SG_SCOPE_DRIFT,
                    severity=drift_severity,
                    file_path=norm_path,
                    line=1,
                    symbol=norm_path,
                    message=(
                        f"Modified file '{norm_path}' has low BM25 task relevance "
                        f"(score={score:.3f}, max={max_score:.3f})."
                    ),
                    suggested_action=(
                        "Verify this file is required for the task, revert unrelated edits, "
                        "or add a reasoned inline ScopeGuard waiver."
                    ),
                )
            )

    # 3. SG-PUBLIC-SIG-CHANGE
    for changed_file, before_ir, after_ir in file_pairs:
        norm_path = _normalize_path(changed_file.file_path)
        if norm_path not in out_of_scope_files:
            continue
        if before_ir is None or after_ir is None:
            continue

        before_symbols = {sym.id: sym for sym in before_ir.symbols}
        waiver_lines = waivers_by_path.get(norm_path, {})

        for after_sym in after_ir.symbols:
            if not after_sym.is_public:
                continue
            before_sym = before_symbols.get(after_sym.id)
            if before_sym is None:
                continue
            if before_sym.signature_hash == after_sym.signature_hash:
                continue
            if _is_symbol_waived(after_sym, SG_PUBLIC_SIG_CHANGE, waiver_lines):
                continue

            violations.append(
                Violation(
                    rule_id=SG_PUBLIC_SIG_CHANGE,
                    severity=sig_severity,
                    file_path=norm_path,
                    line=after_sym.start_line,
                    symbol=after_sym.id,
                    message=(
                        f"Public symbol '{after_sym.name}' changed signature outside "
                        "the requested task scope."
                    ),
                    suggested_action=(
                        "Preserve the existing public signature or document why the "
                        "interface change is required."
                    ),
                )
            )

    return violations
