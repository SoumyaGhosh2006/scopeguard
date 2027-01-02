"""Incremental offline Git log miner for code churn and bug frequency."""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from scopeguard.ir.paths import normalize_repo_path

_BUGFIX_RE = re.compile(r"(?:fix|bug|hotfix|revert)", re.IGNORECASE)
_SKIP_PREFIXES = (".scopeguard", ".docs")


@dataclass(frozen=True)
class CommitRecord:
    """Normalized Git commit metadata and per-file line-change counts."""

    sha: str
    subject: str
    files: tuple[str, ...]
    line_changes: dict[str, int]
    is_bugfix: bool


@dataclass(frozen=True)
class FileHistoryStats:
    """Per-file historical churn and bug-commit summary."""

    file_path: str
    churn_ratio: float
    bug_commits: int
    last_commit_sha: str


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a read-only Git command with strict subprocess safety."""
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )


def _should_skip_path(posix_path: str) -> bool:
    return any(
        posix_path == prefix or posix_path.startswith(f"{prefix}/")
        for prefix in _SKIP_PREFIXES
    )


def _parse_numstat_count(token: str) -> int:
    return 0 if token == "-" else int(token)


def mine_commits(
    repo_root: Path,
    since_sha: str | None = None,
    max_commits: int = 500,
) -> list[CommitRecord]:
    """Mine commit records incrementally from since_sha..HEAD (or HEAD)."""
    head_check = _run_git(repo_root, ["rev-parse", "--verify", "HEAD"])
    if head_check.returncode != 0:
        stderr = head_check.stderr.lower()
        if "needed a single revision" in stderr or "unknown revision" in stderr:
            return []
        raise RuntimeError(f"git rev-parse HEAD failed: {head_check.stderr.strip()}")

    rev_range = f"{since_sha}..HEAD" if since_sha else "HEAD"
    result = _run_git(
        repo_root,
        [
            "log",
            f"--max-count={max_commits}",
            "--numstat",
            "--format=%x1e%H%x00%s",
            rev_range,
        ],
    )
    if result.returncode != 0:
        raise RuntimeError(f"git log failed: {result.stderr.strip()}")

    records: list[CommitRecord] = []
    for chunk in result.stdout.split("\x1e"):
        chunk = chunk.strip("\r\n")
        if not chunk:
            continue

        lines = chunk.splitlines()
        header = lines[0]
        if "\x00" not in header:
            continue
        sha, subject = header.split("\x00", 1)

        line_changes: dict[str, int] = {}
        files: list[str] = []
        for stat_line in lines[1:]:
            parts = stat_line.split("\t")
            if len(parts) != 3:
                continue
            added_raw, deleted_raw, raw_path = parts
            norm_path = normalize_repo_path(raw_path)
            if _should_skip_path(norm_path):
                continue

            changed = _parse_numstat_count(added_raw) + _parse_numstat_count(deleted_raw)
            line_changes[norm_path] = line_changes.get(norm_path, 0) + changed
            if norm_path not in files:
                files.append(norm_path)

        records.append(
            CommitRecord(
                sha=sha.strip(),
                subject=subject.strip(),
                files=tuple(files),
                line_changes=line_changes,
                is_bugfix=bool(_BUGFIX_RE.search(subject)),
            )
        )

    return records


def _count_file_lines(repo_root: Path, file_path: str) -> int:
    target = repo_root / file_path
    if not target.is_file():
        return 0
    with target.open("r", encoding="utf-8", errors="replace") as handle:
        return sum(1 for _ in handle)


def compute_file_stats(
    repo_root: Path,
    commits: list[CommitRecord],
    existing_stats: dict[str, FileHistoryStats] | None = None,
) -> dict[str, FileHistoryStats]:
    """Compute or incrementally update per-file churn_ratio and bug_commits."""
    stats: dict[str, FileHistoryStats] = dict(existing_stats) if existing_stats else {}

    added_changes: dict[str, int] = defaultdict(int)
    added_bugs: dict[str, int] = defaultdict(int)
    latest_sha: dict[str, str] = {}

    for commit in commits:
        for file_path in commit.files:
            added_changes[file_path] += commit.line_changes.get(file_path, 0)
            if commit.is_bugfix:
                added_bugs[file_path] += 1
            if file_path not in latest_sha:
                latest_sha[file_path] = commit.sha

    for file_path, delta_lines in added_changes.items():
        current_lines = max(_count_file_lines(repo_root, file_path), 1)
        prev = stats.get(file_path)
        prev_churn = prev.churn_ratio if prev else 0.0
        prev_bugs = prev.bug_commits if prev else 0

        stats[file_path] = FileHistoryStats(
            file_path=file_path,
            churn_ratio=prev_churn + (delta_lines / current_lines),
            bug_commits=prev_bugs + added_bugs[file_path],
            last_commit_sha=latest_sha[file_path],
        )

    return stats
