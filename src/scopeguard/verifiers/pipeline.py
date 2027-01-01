"""Cheapest-first verification pipeline orchestrator (Stages A -> B -> C -> D)."""

from __future__ import annotations

import heapq
import json
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scopeguard.ir.models import ChangedFile, CheckOutput, FileIR, ModeHint, Violation
from scopeguard.verifiers.stage_a import verify_stage_a
from scopeguard.verifiers.stage_b import StageBThresholds, verify_stage_b

DEFAULT_OVERRIDE_LOG_PATH = Path(".scopeguard") / "override_log.jsonl"

StageFilePair = tuple[ChangedFile, FileIR | None, FileIR | None]
StageHook = Callable[[Sequence[StageFilePair], str, "PipelineConfig", Any | None], list[Violation]]


@dataclass(frozen=True)
class PipelineConfig:
    """Configurable policy and threshold settings matching .scopeguard.toml defaults."""

    allow_paths: tuple[str, ...] = ()
    deny_paths: tuple[str, ...] = ()
    warn_only_rules: tuple[str, ...] = ()
    disabled_rules: tuple[str, ...] = ()
    max_hops: int = 3
    cochange_threshold: float = 0.50
    min_cochange_commits: int = 3
    top_k: int = 5
    bm25_drift_ratio: float = 0.15
    bloat_min_loc: int = 40
    bloat_nesting_delta: int = 2
    bloat_abs_nesting: int = 5
    blast_warn_callers: int = 5
    blast_block_callers: int = 3

    def to_stage_b_thresholds(self) -> StageBThresholds:
        """Build StageBThresholds from pipeline configuration."""
        return StageBThresholds(
            bloat_min_loc=self.bloat_min_loc,
            bloat_nesting_delta=self.bloat_nesting_delta,
            bloat_abs_nesting=self.bloat_abs_nesting,
        )


def _validate_mode(mode: ModeHint) -> ModeHint:
    if mode not in ("preventive", "cleanup"):
        raise ValueError(f"Unsupported verification mode '{mode}'. Expected 'preventive' or 'cleanup'.")
    return mode


def _validate_overrides(
    allow_rules: Sequence[str],
    override_reason: str | None,
) -> tuple[str, ...]:
    cleaned_rules = tuple(dict.fromkeys(r.strip() for r in allow_rules if r.strip()))
    if cleaned_rules and (override_reason is None or not override_reason.strip()):
        raise ValueError(
            "--override-reason must be a non-empty string when --allow-rule is specified."
        )
    return cleaned_rules


def _append_override_log(
    log_path: Path,
    *,
    overridden_by_rule: dict[str, list[Violation]],
    reason: str,
    task: str,
    mode: ModeHint,
) -> None:
    if not overridden_by_rule:
        return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).isoformat()
    with log_path.open("a", encoding="utf-8") as handle:
        for rule_id, items in overridden_by_rule.items():
            record = {
                "timestamp": timestamp,
                "rule_id": rule_id,
                "reason": reason,
                "task": task,
                "mode": mode,
                "overridden_count": len(items),
                "files": sorted({v.file_path for v in items}),
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _apply_policy_and_overrides(
    violations: Sequence[Violation],
    *,
    disabled_rules: frozenset[str],
    warn_only_rules: frozenset[str],
    allow_rules: frozenset[str],
) -> tuple[list[Violation], dict[str, list[Violation]]]:
    """Apply disabled_rules, allow_rules, and warn_only_rules in deterministic order."""
    active: list[Violation] = []
    overridden_by_rule: dict[str, list[Violation]] = defaultdict(list)

    for violation in violations:
        if violation.rule_id in disabled_rules:
            continue
        if violation.rule_id in allow_rules:
            overridden_by_rule[violation.rule_id].append(violation)
            continue
        if violation.rule_id in warn_only_rules and violation.severity == "BLOCK":
            active.append(replace(violation, severity="WARN"))
            continue
        active.append(violation)

    return active, overridden_by_rule


def _has_active_block(violations: Sequence[Violation]) -> bool:
    return any(v.severity == "BLOCK" for v in violations)


def _select_top_k_violations(violations: Sequence[Violation], top_k: int) -> list[Violation]:
    """Extract Top-K violations prioritizing BLOCK over WARN via bounded heap."""
    if top_k <= 0 or not violations:
        return []
    indexed = list(enumerate(violations))
    selected = heapq.nlargest(
        top_k,
        indexed,
        key=lambda item: (
            1 if item[1].severity == "BLOCK" else 0,
            -item[0],
        ),
    )
    selected.sort(key=lambda item: (0 if item[1].severity == "BLOCK" else 1, item[0]))
    return [item[1] for item in selected]


def run_verification_pipeline(
    file_pairs: Sequence[StageFilePair],
    task: str = "",
    *,
    mode: ModeHint = "preventive",
    fail_fast: bool = False,
    config: PipelineConfig | None = None,
    graph: Any | None = None,
    allow_rules: Sequence[str] = (),
    override_reason: str | None = None,
    override_log_path: str | Path = DEFAULT_OVERRIDE_LOG_PATH,
    stage_c_hook: StageHook | None = None,
    stage_d_hook: StageHook | None = None,
) -> CheckOutput:
    """Run cheapest-first verification across Stage A, Stage B, and optional Stage C/D hooks."""
    started = time.perf_counter()
    validated_mode = _validate_mode(mode)
    cfg = config or PipelineConfig()
    normalized_allow = _validate_overrides(allow_rules, override_reason)
    reason_text = override_reason.strip() if override_reason else ""

    disabled_set = frozenset(cfg.disabled_rules)
    warn_only_set = frozenset(cfg.warn_only_rules)
    allow_set = frozenset(normalized_allow)

    if not file_pairs:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return CheckOutput(
            status="PASS",
            exit_code=0,
            mode_hint=validated_mode,
            violations=[],
            metrics={
                "total_violations": 0,
                "block_violations": 0,
                "warn_violations": 0,
                "overridden_violations": 0,
                "short_circuited": 0,
                "stages_run": 0,
                "elapsed_ms": elapsed_ms,
            },
        )

    all_active: list[Violation] = []
    all_overridden: dict[str, list[Violation]] = defaultdict(list)
    stages_run = 0
    short_circuited = False

    def _run_stage(raw_violations: Sequence[Violation]) -> bool:
        nonlocal stages_run, short_circuited
        stages_run += 1
        active, overridden = _apply_policy_and_overrides(
            raw_violations,
            disabled_rules=disabled_set,
            warn_only_rules=warn_only_set,
            allow_rules=allow_set,
        )
        all_active.extend(active)
        for rule_id, items in overridden.items():
            all_overridden[rule_id].extend(items)
        if fail_fast and _has_active_block(active):
            short_circuited = True
            return True
        return False

    # Stage A — Fast AST Integrity
    if not _run_stage(verify_stage_a(file_pairs)):
        # Stage B — Structural Bloat
        if not _run_stage(
            verify_stage_b(
                file_pairs,
                graph=graph,
                thresholds=cfg.to_stage_b_thresholds(),
            )
        ):
            # Stage C — Scope Alignment (hook slot)
            should_continue = True
            if stage_c_hook is not None:
                should_continue = not _run_stage(stage_c_hook(file_pairs, task, cfg, graph))
            # Stage D — Blast Radius & Co-Change (hook slot)
            if should_continue and stage_d_hook is not None:
                _run_stage(stage_d_hook(file_pairs, task, cfg, graph))

    if all_overridden:
        _append_override_log(
            Path(override_log_path),
            overridden_by_rule=all_overridden,
            reason=reason_text,
            task=task,
            mode=validated_mode,
        )

    has_block = _has_active_block(all_active)
    block_count = sum(1 for v in all_active if v.severity == "BLOCK")
    warn_count = len(all_active) - block_count
    overridden_count = sum(len(items) for items in all_overridden.values())
    top_violations = _select_top_k_violations(all_active, cfg.top_k)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

    return CheckOutput(
        status="BLOCK" if has_block else "PASS",
        exit_code=2 if has_block else 0,
        mode_hint=validated_mode,
        violations=top_violations,
        metrics={
            "total_violations": len(all_active),
            "block_violations": block_count,
            "warn_violations": warn_count,
            "overridden_violations": overridden_count,
            "short_circuited": 1 if short_circuited else 0,
            "stages_run": stages_run,
            "elapsed_ms": elapsed_ms,
        },
    )


def format_explain_summary(
    output: CheckOutput,
    *,
    stages_run: Sequence[str] = (),
    short_circuited: bool | None = None,
    overridden_rules: Sequence[str] = (),
) -> str:
    """Format a plain-text diagnostic summary for stderr (--explain)."""
    is_short_circuited = (
        bool(output.metrics.get("short_circuited", 0))
        if short_circuited is None
        else short_circuited
    )
    lines: list[str] = [
        f"ScopeGuard Check Summary: {output.status} (exit_code={output.exit_code}, mode={output.mode_hint})",
    ]
    if stages_run:
        lines.append(f"Stages executed: {', '.join(stages_run)}")
    elif "stages_run" in output.metrics:
        lines.append(f"Stages executed: {int(output.metrics['stages_run'])}")

    if is_short_circuited:
        lines.append("Fail-fast: short-circuited after active BLOCK violation.")

    if overridden_rules:
        lines.append(f"Overridden rules: {', '.join(overridden_rules)}")
    elif output.metrics.get("overridden_violations", 0):
        lines.append(
            f"Overridden violations: {int(output.metrics['overridden_violations'])}"
        )

    if not output.violations:
        lines.append("Violations: none")
    else:
        total = int(output.metrics.get("total_violations", len(output.violations)))
        lines.append(f"Violations (showing {len(output.violations)} of {total}):")
        for idx, violation in enumerate(output.violations, start=1):
            lines.append(
                f"  {idx}. [{violation.severity}] {violation.rule_id} "
                f"{violation.file_path}:{violation.line} ({violation.symbol}) - {violation.message}"
            )
            lines.append(f"     Action: {violation.suggested_action}")

    if "elapsed_ms" in output.metrics:
        lines.append(f"Elapsed: {output.metrics['elapsed_ms']} ms")

    return "\n".join(lines)
