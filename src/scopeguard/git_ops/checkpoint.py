"""Invisible Git checkpointing, atomic rollback, and JSONL audit log."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scopeguard.git_ops.runner import GitOpsError, run_git
from scopeguard.ir import normalize_repo_path

STATE_DIR = ".scopeguard"
CHECKPOINT_FILE = "checkpoint.json"
ROLLBACK_LOG_FILE = "rollback_log.jsonl"
ROLLBACK_PATCHES_DIR = "rollback_patches"
PROTECTED_DIRS = (".scopeguard", ".docs")


def _is_protected(rel_path: str) -> bool:
    return any(
        rel_path == name or rel_path.startswith(f"{name}/") for name in PROTECTED_DIRS
    )


def _list_untracked(repo_root: Path) -> list[str]:
    output = run_git(["ls-files", "--others", "--exclude-standard"], cwd=repo_root)
    paths: set[str] = set()
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        rel = normalize_repo_path(stripped)
        if not _is_protected(rel):
            paths.add(rel)
    return sorted(paths)


def _load_checkpoint(checkpoint_path: Path) -> dict[str, Any]:
    if not checkpoint_path.is_file():
        raise GitOpsError(
            (),
            None,
            "",
            f"Checkpoint file not found: {checkpoint_path}",
        )
    try:
        data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GitOpsError((), None, str(exc), f"Corrupt checkpoint file: {exc}") from exc

    required = ("kind", "head_ref", "ref", "preexisting_untracked")
    if (
        not isinstance(data, dict)
        or any(key not in data for key in required)
        or data["kind"] not in ("head", "stash")
        or not isinstance(data["preexisting_untracked"], list)
    ):
        raise GitOpsError((), None, "", "Invalid checkpoint metadata structure.")
    return data


def _prune_empty_parents(path: Path, stop_at: Path) -> None:
    root = stop_at.resolve()
    parent = path.parent
    while parent.resolve() != root:
        rel = normalize_repo_path(parent, repo_root=root)
        if _is_protected(rel):
            break
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def create_checkpoint(repo_root: str | Path) -> dict[str, Any]:
    """Capture a lightweight Git checkpoint without modifying git stash list."""
    root = Path(repo_root)
    head_ref = run_git(["rev-parse", "HEAD"], cwd=root).strip()
    # git stash create produces an unreachable commit without touching refs/stash.
    stash_ref = run_git(["stash", "create"], cwd=root).strip()

    kind = "stash" if stash_ref else "head"
    ref = stash_ref if stash_ref else head_ref
    checkpoint: dict[str, Any] = {
        "kind": kind,
        "head_ref": head_ref,
        "ref": ref,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "preexisting_untracked": _list_untracked(root),
    }

    state_dir = root / STATE_DIR
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / CHECKPOINT_FILE).write_text(
        json.dumps(checkpoint, indent=2) + "\n",
        encoding="utf-8",
    )
    return checkpoint


def rollback_checkpoint(
    repo_root: str | Path,
    reason: str = "manual_or_check_failure",
    failed_rules: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Restore tracked state and remove only untracked files added post-checkpoint.

    Never executes git clean; pre-existing untracked files, .scopeguard/, and
    .docs/ are always preserved, and discarded diffs are saved to a patch file.
    """
    root = Path(repo_root)
    state_dir = root / STATE_DIR
    checkpoint = _load_checkpoint(state_dir / CHECKPOINT_FILE)

    now = datetime.now(timezone.utc)
    timestamp_utc = now.isoformat()
    # Include microseconds so rapid consecutive rollbacks never overwrite patches.
    patch_stem = now.strftime("%Y%m%dT%H%M%S%fZ")

    diff_text = run_git(["diff", "HEAD"], cwd=root)
    changed_output = run_git(["diff", "--name-only", "HEAD"], cwd=root)
    restored_tracked = sorted(
        {normalize_repo_path(line) for line in changed_output.splitlines() if line.strip()}
    )

    patches_dir = state_dir / ROLLBACK_PATCHES_DIR
    patches_dir.mkdir(parents=True, exist_ok=True)
    patch_path = patches_dir / f"{patch_stem}.patch"
    patch_path.write_text(diff_text, encoding="utf-8")
    recovery_patch_rel = normalize_repo_path(patch_path, repo_root=root)

    if checkpoint["kind"] == "head":
        run_git(
            ["restore", "--staged", "--worktree", "--source", checkpoint["ref"], "."],
            cwd=root,
        )
    else:
        run_git(["reset", "--hard", checkpoint["head_ref"]], cwd=root)
        run_git(["stash", "apply", "--index", checkpoint["ref"]], cwd=root)

    preexisting = {normalize_repo_path(p) for p in checkpoint["preexisting_untracked"]}
    current_untracked = set(_list_untracked(root))
    new_untracked = sorted(current_untracked - preexisting)

    deleted_new: list[str] = []
    root_resolved = root.resolve()
    for rel in new_untracked:
        if _is_protected(rel):
            continue
        candidate = (root / rel).resolve()
        if not str(candidate).startswith(str(root_resolved)):
            continue
        if candidate.is_file() or candidate.is_symlink():
            candidate.unlink()
            deleted_new.append(rel)
            _prune_empty_parents(candidate, root_resolved)

    entry: dict[str, Any] = {
        "timestamp_utc": timestamp_utc,
        "checkpoint_kind": checkpoint["kind"],
        "checkpoint_ref": checkpoint["ref"],
        "trigger_reason": reason,
        "failed_rule_ids": list(failed_rules) if failed_rules else [],
        "restored_tracked_files": restored_tracked,
        "deleted_new_untracked_files": deleted_new,
        "preserved_preexisting_untracked_count": len(preexisting & current_untracked),
        "recovery_patch_path": recovery_patch_rel,
    }

    log_path = state_dir / ROLLBACK_LOG_FILE
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")

    return entry


def read_rollback_log(repo_root: str | Path) -> list[dict[str, Any]]:
    """Read rollback audit entries in chronological order."""
    log_path = Path(repo_root) / STATE_DIR / ROLLBACK_LOG_FILE
    if not log_path.is_file():
        return []

    entries: list[dict[str, Any]] = []
    for line_no, raw in enumerate(
        log_path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            entries.append(json.loads(stripped))
        except json.JSONDecodeError as exc:
            raise GitOpsError(
                (),
                None,
                str(exc),
                f"Corrupt rollback log at line {line_no}: {exc}",
            ) from exc
    return entries
