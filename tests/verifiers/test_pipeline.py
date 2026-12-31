"""Unit tests for the cheapest-first verification pipeline orchestrator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scopeguard.ir.models import (
    AssertionNode,
    ChangedFile,
    FileIR,
    GuardNode,
    SymbolNode,
    Violation,
)
from scopeguard.ir.rules import (
    SG_ASSERT_DEL,
    SG_BLAST_RADIUS,
    SG_BLOAT_COMPLEXITY,
    SG_DEAD_HELPER,
    SG_GUARD_DEL,
    SG_SCOPE_POLICY,
)
from scopeguard.verifiers.pipeline import (
    PipelineConfig,
    format_explain_summary,
    run_verification_pipeline,
)


def _changed_file(file_path: str = "src/app.py") -> ChangedFile:
    return ChangedFile(
        file_path=file_path,
        status="modified",
        old_blob_sha="oldsha",
        new_blob_sha="newsha",
        old_content="def f():\n    pass\n",
        new_content="def f():\n    pass\n",
        added_lines=1,
        deleted_lines=1,
    )


def _func_symbol(
    symbol_id: str,
    name: str,
    *,
    file_path: str = "src/app.py",
    loc: int = 5,
    max_nesting: int = 1,
    is_public: bool = True,
    start_line: int = 1,
) -> SymbolNode:
    return SymbolNode(
        id=symbol_id,
        name=name,
        kind="function",
        file_path=file_path,
        start_line=start_line,
        end_line=start_line + loc,
        loc=loc,
        max_nesting=max_nesting,
        is_public=is_public,
        signature_hash="sig1",
    )


def _stage_a_guard_del_pair(file_path: str = "src/app.py") -> tuple[ChangedFile, FileIR, FileIR]:
    cf = _changed_file(file_path)
    before_ir = FileIR(
        file_path=file_path,
        blob_sha="oldsha",
        language="python",
        guards=(
            GuardNode(
                file_path=file_path,
                parent_symbol_id=f"{file_path}::f",
                kind="null_check",
                line=2,
            ),
        ),
    )
    after_ir = FileIR(
        file_path=file_path,
        blob_sha="newsha",
        language="python",
        guards=(),
    )
    return cf, before_ir, after_ir


def _stage_b_dead_helper_pair(file_path: str = "src/helper.py") -> tuple[ChangedFile, FileIR, FileIR]:
    cf = _changed_file(file_path)
    before_ir = FileIR(
        file_path=file_path,
        blob_sha="oldsha",
        language="python",
        symbols=(),
    )
    after_ir = FileIR(
        file_path=file_path,
        blob_sha="newsha",
        language="python",
        symbols=(
            _func_symbol(
                f"{file_path}::_unused",
                "_unused",
                file_path=file_path,
                loc=4,
                max_nesting=1,
                is_public=False,
            ),
        ),
    )
    return cf, before_ir, after_ir


def test_pipeline_config_defaults_match_spec() -> None:
    cfg = PipelineConfig()
    assert cfg.warn_only_rules == ()
    assert cfg.disabled_rules == ()
    assert cfg.bm25_drift_ratio == 0.15
    assert cfg.blast_warn_callers == 5
    assert cfg.blast_block_callers == 3
    assert cfg.top_k == 5
    assert cfg.max_hops == 3
    assert cfg.cochange_threshold == 0.50
    assert cfg.min_cochange_commits == 3
    assert cfg.bloat_min_loc == 40
    assert cfg.bloat_nesting_delta == 2
    assert cfg.bloat_abs_nesting == 5


def test_empty_diff_returns_pass() -> None:
    output = run_verification_pipeline([], task="noop")
    assert output.status == "PASS"
    assert output.exit_code == 0
    assert output.mode_hint == "preventive"
    assert output.violations == []
    assert output.metrics["total_violations"] == 0
    assert output.metrics["stages_run"] == 0


def test_fail_fast_short_circuits_after_active_stage_a_block() -> None:
    stage_a_pair = _stage_a_guard_del_pair("src/auth.py")
    stage_b_pair = _stage_b_dead_helper_pair("src/helper.py")
    hook_called = False

    def stage_c_hook(*_args: object) -> list[Violation]:
        nonlocal hook_called
        hook_called = True
        return []

    output = run_verification_pipeline(
        [stage_a_pair, stage_b_pair],
        task="fix auth",
        fail_fast=True,
        stage_c_hook=stage_c_hook,
    )

    assert output.status == "BLOCK"
    assert output.exit_code == 2
    assert output.metrics["stages_run"] == 1
    assert output.metrics["short_circuited"] == 1
    assert [v.rule_id for v in output.violations] == [SG_GUARD_DEL]
    assert hook_called is False


def test_fail_fast_does_not_short_circuit_when_stage_a_block_is_overridden_or_downgraded(
    tmp_path: Path,
) -> None:
    stage_a_pair = _stage_a_guard_del_pair("src/auth.py")
    stage_b_pair = _stage_b_dead_helper_pair("src/helper.py")

    # 1) Disabled rule does not short-circuit
    disabled_out = run_verification_pipeline(
        [stage_a_pair, stage_b_pair],
        fail_fast=True,
        config=PipelineConfig(disabled_rules=(SG_GUARD_DEL,)),
    )
    assert disabled_out.status == "PASS"
    assert disabled_out.exit_code == 0
    assert disabled_out.metrics["stages_run"] == 2
    assert disabled_out.metrics["short_circuited"] == 0
    assert [v.rule_id for v in disabled_out.violations] == [SG_DEAD_HELPER]

    # 2) Downgraded warn-only rule does not short-circuit
    warn_only_out = run_verification_pipeline(
        [stage_a_pair, stage_b_pair],
        fail_fast=True,
        config=PipelineConfig(warn_only_rules=(SG_GUARD_DEL,)),
    )
    assert warn_only_out.status == "PASS"
    assert warn_only_out.exit_code == 0
    assert warn_only_out.metrics["stages_run"] == 2
    assert warn_only_out.metrics["short_circuited"] == 0
    assert warn_only_out.violations[0].rule_id == SG_GUARD_DEL
    assert warn_only_out.violations[0].severity == "WARN"

    # 3) Overridden --allow-rule does not short-circuit
    log_path = tmp_path / "override_log.jsonl"
    override_out = run_verification_pipeline(
        [stage_a_pair, stage_b_pair],
        fail_fast=True,
        allow_rules=[SG_GUARD_DEL],
        override_reason="Guard moved to middleware",
        override_log_path=log_path,
    )
    assert override_out.status == "PASS"
    assert override_out.exit_code == 0
    assert override_out.metrics["stages_run"] == 2
    assert override_out.metrics["short_circuited"] == 0
    assert [v.rule_id for v in override_out.violations] == [SG_DEAD_HELPER]


def test_allow_rule_requires_non_empty_override_reason(tmp_path: Path) -> None:
    stage_a_pair = _stage_a_guard_del_pair()
    log_path = tmp_path / "override_log.jsonl"

    with pytest.raises(ValueError, match="--override-reason"):
        run_verification_pipeline(
            [stage_a_pair],
            allow_rules=[SG_GUARD_DEL],
            override_reason=None,
            override_log_path=log_path,
        )

    with pytest.raises(ValueError, match="--override-reason"):
        run_verification_pipeline(
            [stage_a_pair],
            allow_rules=[SG_GUARD_DEL],
            override_reason="   ",
            override_log_path=log_path,
        )

    assert not log_path.exists()


def test_override_audit_jsonl_logging_appends_records(tmp_path: Path) -> None:
    pair = _stage_a_guard_del_pair("src/auth.py")
    log_path = tmp_path / ".scopeguard" / "override_log.jsonl"

    out1 = run_verification_pipeline(
        [pair],
        task="refactor auth",
        mode="cleanup",
        allow_rules=[SG_GUARD_DEL],
        override_reason="Validated in outer gateway",
        override_log_path=log_path,
    )
    out2 = run_verification_pipeline(
        [pair],
        task="second pass",
        mode="preventive",
        allow_rules=[SG_GUARD_DEL],
        override_reason="Temporary waiver for migration",
        override_log_path=log_path,
    )

    assert out1.status == "PASS"
    assert out1.metrics["overridden_violations"] == 1
    assert out2.status == "PASS"

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["rule_id"] == SG_GUARD_DEL
    assert first["reason"] == "Validated in outer gateway"
    assert first["task"] == "refactor auth"
    assert first["mode"] == "cleanup"
    assert first["overridden_count"] == 1
    assert first["files"] == ["src/auth.py"]
    assert "timestamp" in first
    assert second["reason"] == "Temporary waiver for migration"
    assert second["mode"] == "preventive"


def test_mode_handling_and_validation() -> None:
    out_cleanup = run_verification_pipeline([], mode="cleanup")
    assert out_cleanup.mode_hint == "cleanup"

    with pytest.raises(ValueError, match="Unsupported verification mode"):
        run_verification_pipeline([], mode="invalid")  # type: ignore[arg-type]


def test_top_k_prioritizes_block_over_warn() -> None:
    cf = _changed_file("src/many.py")
    before_ir = FileIR(
        file_path="src/many.py",
        blob_sha="old",
        language="python",
        assertions=(
            AssertionNode("src/many.py", "src/many.py::t", "assert", 10, "assert x"),
        ),
    )
    after_ir = FileIR(
        file_path="src/many.py",
        blob_sha="new",
        language="python",
        symbols=(
            _func_symbol("src/many.py::_h1", "_h1", file_path="src/many.py", is_public=False, start_line=1),
            _func_symbol("src/many.py::_h2", "_h2", file_path="src/many.py", is_public=False, start_line=10),
            _func_symbol("src/many.py::_h3", "_h3", file_path="src/many.py", is_public=False, start_line=20),
        ),
    )

    output = run_verification_pipeline(
        [(cf, before_ir, after_ir)],
        config=PipelineConfig(top_k=2),
    )
    assert output.status == "BLOCK"
    assert output.exit_code == 2
    assert output.metrics["total_violations"] == 4
    assert len(output.violations) == 2
    assert output.violations[0].rule_id == SG_ASSERT_DEL
    assert output.violations[0].severity == "BLOCK"


def test_stage_c_and_d_hooks_integration_and_fail_fast() -> None:
    pair = (_changed_file("src/clean.py"), None, FileIR("src/clean.py", "new", "python"))
    calls: list[str] = []

    def stage_c_hook(_pairs: object, task: str, cfg: PipelineConfig, _graph: object) -> list[Violation]:
        calls.append(f"C:{task}:{cfg.bm25_drift_ratio}")
        return [
            Violation(
                rule_id=SG_SCOPE_POLICY,
                severity="BLOCK",
                file_path="src/clean.py",
                line=1,
                symbol="src/clean.py",
                message="Denied path modified.",
                suggested_action="Revert changes to denied path.",
            )
        ]

    def stage_d_hook(*_args: object) -> list[Violation]:
        calls.append("D")
        return [
            Violation(
                rule_id=SG_BLAST_RADIUS,
                severity="WARN",
                file_path="src/clean.py",
                line=1,
                symbol="src/clean.py::f",
                message="High blast radius.",
                suggested_action="Review callers.",
            )
        ]

    # Without fail_fast: both C and D run
    full_out = run_verification_pipeline(
        [pair],
        task="update api",
        fail_fast=False,
        stage_c_hook=stage_c_hook,
        stage_d_hook=stage_d_hook,
    )
    assert calls == ["C:update api:0.15", "D"]
    assert full_out.status == "BLOCK"
    assert full_out.metrics["stages_run"] == 4
    assert len(full_out.violations) == 2

    # With fail_fast: Stage C BLOCK prevents Stage D from running
    calls.clear()
    ff_out = run_verification_pipeline(
        [pair],
        task="update api",
        fail_fast=True,
        stage_c_hook=stage_c_hook,
        stage_d_hook=stage_d_hook,
    )
    assert calls == ["C:update api:0.15"]
    assert ff_out.status == "BLOCK"
    assert ff_out.metrics["stages_run"] == 3
    assert ff_out.metrics["short_circuited"] == 1


def test_format_explain_summary_plain_text_output() -> None:
    block_out = run_verification_pipeline(
        [_stage_a_guard_del_pair("src/auth.py")],
        task="fix auth",
        mode="preventive",
        fail_fast=True,
    )
    summary = format_explain_summary(
        block_out,
        stages_run=["stage_a"],
        overridden_rules=[SG_BLOAT_COMPLEXITY],
    )
    assert "ScopeGuard Check Summary: BLOCK (exit_code=2, mode=preventive)" in summary
    assert "Stages executed: stage_a" in summary
    assert "Fail-fast: short-circuited" in summary
    assert f"Overridden rules: {SG_BLOAT_COMPLEXITY}" in summary
    assert f"[BLOCK] {SG_GUARD_DEL} src/auth.py:2" in summary
    assert "Action:" in summary
    assert "\x1b[" not in summary

    pass_out = run_verification_pipeline([], mode="cleanup")
    pass_summary = format_explain_summary(pass_out)
    assert "ScopeGuard Check Summary: PASS (exit_code=0, mode=cleanup)" in pass_summary
    assert "Violations: none" in pass_summary
