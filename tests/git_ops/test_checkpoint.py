"""Unit tests for Git checkpointing, atomic rollback, and JSONL audit log."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scopeguard.git_ops import (
    GitOpsError,
    create_checkpoint,
    read_rollback_log,
    rollback_checkpoint,
    run_git,
)

EXPECTED_LOG_KEYS = {
    "timestamp_utc",
    "checkpoint_kind",
    "checkpoint_ref",
    "trigger_reason",
    "failed_rule_ids",
    "restored_tracked_files",
    "deleted_new_untracked_files",
    "preserved_preexisting_untracked_count",
    "recovery_patch_path",
}


def _init_repo(repo: Path) -> None:
    run_git(["init", "-b", "main"], cwd=repo)
    run_git(["config", "user.name", "Test Dev"], cwd=repo)
    run_git(["config", "user.email", "test@example.com"], cwd=repo)
    (repo / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    run_git(["add", "app.py"], cwd=repo)
    run_git(["commit", "-m", "initial commit"], cwd=repo)


def test_clean_checkpoint_and_rollback(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    docs_note = tmp_path / ".docs" / "notes.md"
    docs_note.parent.mkdir()
    docs_note.write_text("keep me\n", encoding="utf-8")

    cp = create_checkpoint(tmp_path)
    assert cp["kind"] == "head"
    assert cp["preexisting_untracked"] == []
    assert run_git(["stash", "list"], cwd=tmp_path).strip() == ""

    # Simulate AI edits: modify tracked file and add a nested untracked file.
    (tmp_path / "app.py").write_text("def greet():\n    return 'broken'\n", encoding="utf-8")
    extra = tmp_path / "nested" / "extra.py"
    extra.parent.mkdir()
    extra.write_text("x = 1\n", encoding="utf-8")

    entry = rollback_checkpoint(
        tmp_path,
        reason="check_failed",
        failed_rules=["SG-ASSERT-DEL"],
    )

    assert set(entry.keys()) == EXPECTED_LOG_KEYS
    assert entry["checkpoint_kind"] == "head"
    assert entry["trigger_reason"] == "check_failed"
    assert entry["failed_rule_ids"] == ["SG-ASSERT-DEL"]
    assert entry["restored_tracked_files"] == ["app.py"]
    assert entry["deleted_new_untracked_files"] == ["nested/extra.py"]
    assert entry["preserved_preexisting_untracked_count"] == 0

    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "def greet():\n    return 'hi'\n"
    assert not extra.exists()
    assert not extra.parent.exists()
    assert docs_note.exists()
    assert run_git(["stash", "list"], cwd=tmp_path).strip() == ""

    patch_file = tmp_path / entry["recovery_patch_path"]
    assert patch_file.is_file()
    assert "-    return 'hi'" in patch_file.read_text(encoding="utf-8")
    assert "+    return 'broken'" in patch_file.read_text(encoding="utf-8")


def test_dirty_checkpoint_preserves_staged_unstaged_and_preexisting_untracked(
    tmp_path: Path,
) -> None:
    _init_repo(tmp_path)
    (tmp_path / "other.py").write_text("val = 1\n", encoding="utf-8")
    run_git(["add", "other.py"], cwd=tmp_path)
    run_git(["commit", "-m", "add other"], cwd=tmp_path)

    # Pre-existing developer work: staged edit, unstaged edit, and untracked file.
    (tmp_path / "app.py").write_text("def greet():\n    return 'staged'\n", encoding="utf-8")
    run_git(["add", "app.py"], cwd=tmp_path)
    (tmp_path / "other.py").write_text("val = 2\n", encoding="utf-8")
    dev_scratch = tmp_path / "scratch.txt"
    dev_scratch.write_text("keep scratch\n", encoding="utf-8")

    cp = create_checkpoint(tmp_path)
    assert cp["kind"] == "stash"
    assert cp["preexisting_untracked"] == ["scratch.txt"]
    assert run_git(["stash", "list"], cwd=tmp_path).strip() == ""

    # AI overwrites both tracked files and adds a brand-new untracked file.
    (tmp_path / "app.py").write_text("def greet():\n    return 'ai_mess'\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("val = 999\n", encoding="utf-8")
    ai_file = tmp_path / "ai_junk.py"
    ai_file.write_text("pass\n", encoding="utf-8")

    entry = rollback_checkpoint(tmp_path, reason="retry_limit")

    assert entry["checkpoint_kind"] == "stash"
    assert entry["deleted_new_untracked_files"] == ["ai_junk.py"]
    assert entry["preserved_preexisting_untracked_count"] == 1
    assert dev_scratch.read_text(encoding="utf-8") == "keep scratch\n"
    assert not ai_file.exists()
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "def greet():\n    return 'staged'\n"
    assert (tmp_path / "other.py").read_text(encoding="utf-8") == "val = 2\n"
    assert run_git(["diff", "--cached", "--name-only"], cwd=tmp_path).strip() == "app.py"
    assert run_git(["stash", "list"], cwd=tmp_path).strip() == ""


def test_read_rollback_log_and_consecutive_patches_do_not_collide(
    tmp_path: Path,
) -> None:
    _init_repo(tmp_path)
    assert read_rollback_log(tmp_path) == []

    create_checkpoint(tmp_path)
    (tmp_path / "app.py").write_text("def greet():\n    return 'one'\n", encoding="utf-8")
    first = rollback_checkpoint(tmp_path, reason="first")

    (tmp_path / "app.py").write_text("def greet():\n    return 'two'\n", encoding="utf-8")
    second = rollback_checkpoint(tmp_path, reason="second")

    assert first["recovery_patch_path"] != second["recovery_patch_path"]
    assert (tmp_path / first["recovery_patch_path"]).is_file()
    assert (tmp_path / second["recovery_patch_path"]).is_file()

    log = read_rollback_log(tmp_path)
    assert len(log) == 2
    assert [item["trigger_reason"] for item in log] == ["first", "second"]


def test_missing_or_corrupt_checkpoint_and_log_raise_git_ops_error(
    tmp_path: Path,
) -> None:
    _init_repo(tmp_path)

    with pytest.raises(GitOpsError, match="not found"):
        rollback_checkpoint(tmp_path)

    cp_path = tmp_path / ".scopeguard" / "checkpoint.json"
    cp_path.parent.mkdir(parents=True, exist_ok=True)
    cp_path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(GitOpsError, match="Corrupt"):
        rollback_checkpoint(tmp_path)

    cp_path.write_text(json.dumps({"kind": "invalid"}), encoding="utf-8")
    with pytest.raises(GitOpsError, match="Invalid"):
        rollback_checkpoint(tmp_path)

    log_path = tmp_path / ".scopeguard" / "rollback_log.jsonl"
    log_path.write_text("bad json line\n", encoding="utf-8")
    with pytest.raises(GitOpsError, match="Corrupt rollback log"):
        read_rollback_log(tmp_path)


def test_run_git_raises_git_ops_error_on_nonzero_exit(tmp_path: Path) -> None:
    with pytest.raises(GitOpsError) as exc_info:
        run_git(["rev-parse", "HEAD"], cwd=tmp_path)
    assert exc_info.value.returncode is not None
    assert exc_info.value.returncode != 0
