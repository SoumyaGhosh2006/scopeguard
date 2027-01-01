"""Unit tests for content-addressed FileIR caching, Git history, and violations."""

from __future__ import annotations

from pathlib import Path

import pytest

from scopeguard.ir import (
    SG_ASSERT_DEL,
    AssertionNode,
    FileIR,
    GuardNode,
    ReferenceEdge,
    SymbolNode,
)
from scopeguard.storage import ScopeGuardCache


def _sample_file_ir(file_path: str = "src/app.py", blob_sha: str = "sha_v1") -> FileIR:
    sym_b = SymbolNode(
        id="src/app.py::module::helper",
        name="helper",
        kind="function",
        file_path=file_path,
        start_line=10,
        end_line=15,
        loc=6,
        max_nesting=1,
        is_public=False,
        signature_hash="sig_h",
    )
    sym_a = SymbolNode(
        id="src/app.py::module::login",
        name="login",
        kind="function",
        file_path=file_path,
        start_line=1,
        end_line=8,
        loc=8,
        max_nesting=2,
        is_public=True,
        signature_hash="sig_l",
    )
    edge = ReferenceEdge(
        source_id=sym_a.id,
        target_id=sym_b.id,
        kind="calls",
        confidence=1.0,
    )
    guard = GuardNode(
        file_path=file_path,
        parent_symbol_id=sym_a.id,
        kind="auth_check",
        line=3,
    )
    assertion = AssertionNode(
        file_path=file_path,
        parent_symbol_id=sym_a.id,
        kind="assert",
        line=7,
        raw_tag="assert token is not None",
    )
    return FileIR(
        file_path=file_path,
        blob_sha=blob_sha,
        language="python",
        symbols=(sym_b, sym_a),
        edges=(edge,),
        guards=(guard,),
        assertions=(assertion,),
    )


def test_file_ir_round_trip_is_lossless_and_duplicate_free(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    ir_in = _sample_file_ir(r"src\app.py", "sha_v1")

    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()
        assert cache.has_blob("sha_v1") is False
        assert cache.get_file_ir(r"src\app.py", "sha_v1") is None

        # Save twice to verify keyless ir_edges/guards/assertions do not duplicate.
        cache.save_file_ir(ir_in)
        cache.save_file_ir(ir_in)

        assert cache.has_blob("sha_v1") is True
        assert cache.get_cached_blob_map() == {"src/app.py": "sha_v1"}

        ir_out = cache.get_file_ir(r"src\app.py", "sha_v1")
        assert ir_out is not None
        assert ir_out.file_path == "src/app.py"
        assert ir_out.blob_sha == "sha_v1"
        assert ir_out.language == "python"
        assert len(ir_out.symbols) == 2
        assert [s.id for s in ir_out.symbols] == [
            "src/app.py::module::helper",
            "src/app.py::module::login",
        ]
        assert ir_out.symbols[1].is_public is True
        assert ir_out.symbols[0].is_public is False
        assert len(ir_out.edges) == 1
        assert len(ir_out.guards) == 1
        assert len(ir_out.assertions) == 1


def test_branch_switch_reuses_previously_cached_blob_and_handles_empty_file(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        ir_v1 = _sample_file_ir("src/ui.tsx", "sha_branch_a")
        ir_v2 = _sample_file_ir("src/ui.tsx", "sha_branch_b")
        cache.save_file_ir(ir_v1)
        cache.save_file_ir(ir_v2)

        assert cache.get_cached_blob_map() == {"src/ui.tsx": "sha_branch_b"}
        # Switching back to branch A still gets a cache hit on sha_branch_a.
        reused = cache.get_file_ir("src/ui.tsx", "sha_branch_a")
        assert reused is not None
        assert reused.blob_sha == "sha_branch_a"
        assert reused.language == "tsx"

        # Empty file with zero IR nodes still registers as cached.
        empty_ir = FileIR(file_path="src/empty.py", blob_sha="sha_empty", language="python")
        cache.save_file_ir(empty_ir)
        assert cache.has_blob("sha_empty") is True
        assert cache.get_file_ir("src/empty.py", "sha_empty") == empty_ir


def test_git_file_stats_and_cochange_partner_filtering(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        cache.upsert_git_file_stats(r"src\auth.py", 0.4, 2, "aaa111")
        cache.upsert_git_file_stats("src/auth.py", 0.75, 5, "bbb222")
        row = cache.connection.execute(
            "SELECT churn_ratio, bug_commits, last_commit_sha "
            "FROM git_file_stats WHERE file_path = ?",
            ("src/auth.py",),
        ).fetchone()
        assert row["churn_ratio"] == pytest.approx(0.75)
        assert row["bug_commits"] == 5
        assert row["last_commit_sha"] == "bbb222"

        # Exact boundary: co_count=3, ratio=0.5 -> included (>=).
        cache.upsert_git_cochange(r"src\schema.py", r"src\validator.py", 3, 6, 4)
        # Too few commits: co_count=2, ratio=1.0 -> excluded.
        cache.upsert_git_cochange("src/schema.py", "src/tiny.py", 2, 2, 2)
        # Low ratio: co_count=3, ratio=0.3 -> excluded.
        cache.upsert_git_cochange("src/schema.py", "src/noise.py", 3, 10, 10)
        # Zero denominator -> safely excluded.
        cache.upsert_git_cochange("src/schema.py", "src/zero.py", 3, 0, 3)

        from_schema = cache.get_cochange_partners("src/schema.py", min_ratio=0.5, min_commits=3)
        assert from_schema == {"src/validator.py": pytest.approx(0.5)}

        # Bidirectional lookup works when queried from file_b side.
        from_validator = cache.get_cochange_partners(
            r"src\validator.py",
            min_ratio=0.5,
            min_commits=3,
        )
        assert from_validator == {"src/schema.py": pytest.approx(0.75)}


def test_violation_history_increments_and_defaults_to_zero(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        assert cache.get_violation_count(SG_ASSERT_DEL, "tests/test_a.py") == 0
        cache.record_violation(SG_ASSERT_DEL, r"tests\test_a.py")
        cache.record_violation(SG_ASSERT_DEL, "tests/test_a.py")
        assert cache.get_violation_count(SG_ASSERT_DEL, "tests/test_a.py") == 2
