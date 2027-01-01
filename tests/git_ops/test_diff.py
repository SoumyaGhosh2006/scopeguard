"""Unit tests for the Git diff reader and ChangedFile builder."""

from __future__ import annotations

from pathlib import Path

from scopeguard.git_ops import (
    collect_changed_files,
    create_checkpoint,
    run_git,
)
from scopeguard.git_ops import diff as diff_module


def _init_repo(repo: Path) -> None:
    run_git(["init", "-b", "main"], cwd=repo)
    run_git(["config", "user.name", "Test Dev"], cwd=repo)
    run_git(["config", "user.email", "test@example.com"], cwd=repo)
    (repo / "keep.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (repo / "remove.py").write_text("old = True\n", encoding="utf-8")
    (repo / "rename_me.py").write_text("def f():\n    return 42\n", encoding="utf-8")
    run_git(["add", "."], cwd=repo)
    run_git(["commit", "-m", "initial commit"], cwd=repo)


def test_collect_changed_files_handles_all_statuses_and_ignores_protected(
    tmp_path: Path,
) -> None:
    _init_repo(tmp_path)

    # Modified (unstaged)
    (tmp_path / "keep.py").write_text("a = 1\nb = 3\nc = 4\n", encoding="utf-8")
    # Deleted
    run_git(["rm", "remove.py"], cwd=tmp_path)
    # Renamed
    run_git(["mv", "rename_me.py", "renamed.py"], cwd=tmp_path)
    # Added (staged)
    (tmp_path / "staged_new.py").write_text("x = 10\ny = 20\n", encoding="utf-8")
    run_git(["add", "staged_new.py"], cwd=tmp_path)
    # Untracked
    (tmp_path / "untracked.py").write_text("u = 1\n", encoding="utf-8")
    # Protected folders that must always be ignored
    docs_file = tmp_path / ".docs" / "notes.md"
    docs_file.parent.mkdir()
    docs_file.write_text("ignored doc\n", encoding="utf-8")
    sg_file = tmp_path / ".scopeguard" / "state.json"
    sg_file.parent.mkdir()
    sg_file.write_text("{}\n", encoding="utf-8")

    results = {item.file_path: item for item in collect_changed_files(tmp_path)}
    assert set(results.keys()) == {
        "keep.py",
        "remove.py",
        "renamed.py",
        "staged_new.py",
        "untracked.py",
    }

    mod = results["keep.py"]
    assert mod.status == "modified"
    assert mod.old_path is None
    assert mod.old_blob_sha is not None and mod.new_blob_sha is not None
    assert mod.old_blob_sha != mod.new_blob_sha
    assert mod.old_content == "a = 1\nb = 2\n"
    assert mod.new_content == "a = 1\nb = 3\nc = 4\n"
    assert mod.added_lines == 2
    assert mod.deleted_lines == 1

    deleted = results["remove.py"]
    assert deleted.status == "deleted"
    assert deleted.old_blob_sha is not None
    assert deleted.old_content == "old = True\n"
    assert deleted.new_blob_sha is None
    assert deleted.new_content is None
    assert deleted.deleted_lines == 1

    renamed = results["renamed.py"]
    assert renamed.status == "renamed"
    assert renamed.old_path == "rename_me.py"
    assert renamed.old_blob_sha is not None
    assert renamed.new_blob_sha is not None
    assert renamed.old_content == "def f():\n    return 42\n"
    assert renamed.new_content == "def f():\n    return 42\n"

    staged = results["staged_new.py"]
    assert staged.status == "added"
    assert staged.old_blob_sha is None
    assert staged.old_content is None
    assert staged.new_blob_sha is not None
    assert staged.added_lines == 2

    untracked = results["untracked.py"]
    assert untracked.status == "added"
    assert untracked.old_blob_sha is None
    assert untracked.old_content is None
    assert untracked.new_blob_sha is not None
    assert untracked.new_content == "u = 1\n"
    assert untracked.added_lines == 1
    assert untracked.deleted_lines == 0


def test_collect_changed_files_skips_tracked_and_untracked_binaries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _init_repo(tmp_path)
    (tmp_path / "img.bin").write_bytes(b"\x89PNG\x00\x01\x02")
    run_git(["add", "img.bin"], cwd=tmp_path)
    run_git(["commit", "-m", "add binary"], cwd=tmp_path)

    (tmp_path / "img.bin").write_bytes(b"\x89PNG\x00\x09\x08\x07")
    (tmp_path / "new.bin").write_bytes(b"hello\x00world")
    (tmp_path / "text.py").write_text("ok = True\n", encoding="utf-8")

    called_cmds: list[list[str]] = []
    real_run_git = diff_module.run_git

    def spy_run_git(args, cwd, timeout=10):
        called_cmds.append(list(args))
        return real_run_git(args, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(diff_module, "run_git", spy_run_git)

    results = collect_changed_files(tmp_path)
    assert [item.file_path for item in results] == ["text.py"]
    assert not any(
        cmd[0] in ("ls-tree", "show", "hash-object") and any("img.bin" in arg for arg in cmd)
        for cmd in called_cmds
    )


def test_collect_changed_files_uses_checkpoint_stash_ref_by_default(
    tmp_path: Path,
) -> None:
    _init_repo(tmp_path)
    head_sha = run_git(["rev-parse", "HEAD"], cwd=tmp_path).strip()

    # Pre-existing developer edit captured inside the dirty checkpoint.
    (tmp_path / "keep.py").write_text("a = 1\nb = 99\n", encoding="utf-8")
    cp = create_checkpoint(tmp_path)
    assert cp["kind"] == "stash"

    # Subsequent AI edit in a different file.
    (tmp_path / "remove.py").write_text("old = False\n", encoding="utf-8")

    since_checkpoint = collect_changed_files(tmp_path)
    assert [item.file_path for item in since_checkpoint] == ["remove.py"]

    # Explicit base_ref overrides checkpoint.json and compares against HEAD.
    since_head = {
        item.file_path: item for item in collect_changed_files(tmp_path, base_ref=head_sha)
    }
    assert set(since_head.keys()) == {"keep.py", "remove.py"}
