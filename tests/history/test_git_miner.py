"""Unit tests for incremental offline Git log miner."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scopeguard.history.git_miner import (
    CommitRecord,
    FileHistoryStats,
    compute_file_stats,
    mine_commits,
)


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        shell=False,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return res.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    return repo


def _commit_file(repo: Path, rel_path: str, content: str, message: str) -> str:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", rel_path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def test_empty_repo_returns_empty_list(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert mine_commits(repo) == []
    assert compute_file_stats(repo, []) == {}


def test_initial_and_incremental_mining_without_double_counting(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    sha1 = _commit_file(repo, "src/app.py", "a = 1\nb = 2\n", "feat: initial app")
    sha2 = _commit_file(repo, "src/app.py", "a = 1\nb = 3\nc = 4\n", "fix: handle edge case")

    initial = mine_commits(repo)
    assert len(initial) == 2
    assert initial[0].sha == sha2
    assert initial[0].is_bugfix is True
    assert initial[1].sha == sha1
    assert initial[1].is_bugfix is False

    stats_v1 = compute_file_stats(repo, initial)
    assert stats_v1["src/app.py"].bug_commits == 1
    assert stats_v1["src/app.py"].last_commit_sha == sha2
    # 2 lines added in sha1 + (1 del + 2 add) = 3 in sha2 -> 5 / 3 lines
    assert stats_v1["src/app.py"].churn_ratio == pytest.approx(5 / 3)

    # Incremental run from sha2: no new commits yet.
    assert mine_commits(repo, since_sha=sha2) == []

    # Add a third commit and mine incrementally from sha2.
    sha3 = _commit_file(repo, "src/app.py", "a = 1\nb = 3\nc = 4\nd = 5\n", "hotfix: patch")
    delta = mine_commits(repo, since_sha=sha2)
    assert [c.sha for c in delta] == [sha3]

    stats_v2 = compute_file_stats(repo, delta, existing_stats=stats_v1)
    assert stats_v2["src/app.py"].bug_commits == 2
    assert stats_v2["src/app.py"].last_commit_sha == sha3
    assert stats_v2["src/app.py"].churn_ratio == pytest.approx((5 / 3) + (1 / 4))


def test_skips_scopeguard_and_docs_and_handles_binary_and_deleted_files(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, ".scopeguard/cache.txt", "ignored\n", "chore: cache")
    _commit_file(repo, ".docs/notes.md", "ignored\n", "docs: notes")

    # Binary file produces '-' in git log --numstat.
    bin_file = repo / "assets" / "logo.bin"
    bin_file.parent.mkdir(parents=True, exist_ok=True)
    bin_file.write_bytes(b"\x00\x01\x02\xff")
    _git(repo, "add", "assets/logo.bin")
    _git(repo, "commit", "-m", "feat: add binary")

    # Deleted file should not cause ZeroDivisionError in compute_file_stats.
    _commit_file(repo, "temp.py", "x = 1\n", "feat: add temp")
    (repo / "temp.py").unlink()
    _git(repo, "rm", "temp.py")
    _git(repo, "commit", "-m", "revert: remove temp")

    commits = mine_commits(repo)
    all_files = {f for c in commits for f in c.files}
    assert ".scopeguard/cache.txt" not in all_files
    assert ".docs/notes.md" not in all_files
    assert "assets/logo.bin" in all_files
    assert "temp.py" in all_files

    stats = compute_file_stats(repo, commits)
    assert stats["assets/logo.bin"].churn_ratio == 0.0
    assert stats["temp.py"].bug_commits == 1
    assert stats["temp.py"].churn_ratio > 0.0


def test_cold_start_new_untracked_file_not_in_stats(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "main.py", "print(1)\n", "feat: init")
    (repo / "brand_new.py").write_text("print(2)\n", encoding="utf-8")

    commits = mine_commits(repo)
    stats = compute_file_stats(repo, commits)
    assert "main.py" in stats
    assert "brand_new.py" not in stats
