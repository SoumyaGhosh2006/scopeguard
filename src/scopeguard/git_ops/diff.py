"""Diff reader turning working-tree changes into frozen ChangedFile objects."""

from __future__ import annotations

from pathlib import Path

from scopeguard.git_ops.checkpoint import (
    CHECKPOINT_FILE,
    STATE_DIR,
    _is_protected,
    _list_untracked,
    _load_checkpoint,
)
from scopeguard.git_ops.runner import run_git
from scopeguard.ir import ChangedFile, ChangeStatus, normalize_repo_path

_BINARY_SNIFF_BYTES = 8192


def _resolve_base_ref(repo_root: Path, base_ref: str | None) -> str:
    if base_ref is not None:
        return base_ref
    checkpoint_path = repo_root / STATE_DIR / CHECKPOINT_FILE
    if checkpoint_path.is_file():
        return str(_load_checkpoint(checkpoint_path)["ref"])
    return "HEAD"


def _is_binary_file(path: Path) -> bool:
    with path.open("rb") as handle:
        return b"\x00" in handle.read(_BINARY_SNIFF_BYTES)


def _parse_numstat_z(output: str) -> tuple[dict[str, tuple[int, int]], set[str]]:
    """Parse `git diff --numstat -M -z` output into counts and binary paths."""
    stats: dict[str, tuple[int, int]] = {}
    binary_paths: set[str] = set()
    tokens = output.split("\0")
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if not entry:
            continue
        parts = entry.split("\t", maxsplit=2)
        if len(parts) < 3:
            continue
        added_str, deleted_str, path_part = parts
        if path_part == "":
            # Rename/copy format under -z: "<added>\t<deleted>\t\0<old>\0<new>\0"
            if idx + 1 >= len(tokens):
                break
            old_raw = tokens[idx]
            new_raw = tokens[idx + 1]
            idx += 2
            key = normalize_repo_path(new_raw or old_raw)
        else:
            key = normalize_repo_path(path_part)

        if added_str == "-" or deleted_str == "-":
            binary_paths.add(key)
        else:
            stats[key] = (int(added_str), int(deleted_str))
    return stats, binary_paths


def _parse_name_status_z(output: str) -> list[tuple[ChangeStatus, str, str | None]]:
    """Parse `git diff --name-status -M -z` output into (status, path, old_path)."""
    entries: list[tuple[ChangeStatus, str, str | None]] = []
    tokens = output.split("\0")
    idx = 0
    while idx < len(tokens):
        code = tokens[idx]
        idx += 1
        if not code:
            continue
        tag = code[0]
        if tag in ("R", "C"):
            if idx + 1 >= len(tokens):
                break
            old_path = normalize_repo_path(tokens[idx])
            new_path = normalize_repo_path(tokens[idx + 1])
            idx += 2
            if tag == "R":
                entries.append(("renamed", new_path, old_path))
            else:
                entries.append(("added", new_path, None))
        else:
            if idx >= len(tokens):
                break
            path = normalize_repo_path(tokens[idx])
            idx += 1
            if tag == "A":
                entries.append(("added", path, None))
            elif tag == "D":
                entries.append(("deleted", path, None))
            else:
                entries.append(("modified", path, None))
    return entries


def _git_blob_sha(repo_root: Path, ref: str, rel_path: str) -> str | None:
    output = run_git(["ls-tree", ref, "--", rel_path], cwd=repo_root).strip()
    if not output:
        return None
    parts = output.split()
    return parts[2] if len(parts) >= 3 else None


def collect_changed_files(
    repo_root: str | Path,
    base_ref: str | None = None,
) -> list[ChangedFile]:
    """Collect working-tree changes against base_ref as frozen ChangedFile records."""
    root = Path(repo_root)
    ref = _resolve_base_ref(root, base_ref)

    numstat_out = run_git(["diff", "--numstat", "-M", "-z", ref], cwd=root)
    stats, binary_paths = _parse_numstat_z(numstat_out)

    status_out = run_git(["diff", "--name-status", "-M", "-z", ref], cwd=root)
    raw_entries = _parse_name_status_z(status_out)

    changed: dict[str, ChangedFile] = {}
    for status, file_path, old_path in raw_entries:
        if _is_protected(file_path) or (old_path is not None and _is_protected(old_path)):
            continue
        if file_path in binary_paths:
            continue

        added_lines, deleted_lines = stats.get(file_path, (0, 0))

        old_blob_sha: str | None = None
        old_content: str | None = None
        if status in ("modified", "deleted", "renamed"):
            lookup = old_path if old_path is not None else file_path
            old_blob_sha = _git_blob_sha(root, ref, lookup)
            old_content = run_git(["show", f"{ref}:{lookup}"], cwd=root)

        new_blob_sha: str | None = None
        new_content: str | None = None
        if status in ("added", "modified", "renamed"):
            full_path = root / file_path
            if full_path.is_file():
                if _is_binary_file(full_path):
                    continue
                new_blob_sha = run_git(["hash-object", "--", file_path], cwd=root).strip()
                new_content = full_path.read_text(encoding="utf-8", errors="replace")

        changed[file_path] = ChangedFile(
            file_path=file_path,
            status=status,
            old_path=old_path,
            old_blob_sha=old_blob_sha,
            new_blob_sha=new_blob_sha,
            old_content=old_content,
            new_content=new_content,
            added_lines=added_lines,
            deleted_lines=deleted_lines,
        )

    for rel in _list_untracked(root):
        if rel in changed or _is_protected(rel):
            continue
        full_path = root / rel
        if not full_path.is_file() or _is_binary_file(full_path):
            continue
        new_content = full_path.read_text(encoding="utf-8", errors="replace")
        new_blob_sha = run_git(["hash-object", "--", rel], cwd=root).strip()
        changed[rel] = ChangedFile(
            file_path=rel,
            status="added",
            old_path=None,
            old_blob_sha=None,
            new_blob_sha=new_blob_sha,
            old_content=None,
            new_content=new_content,
            added_lines=len(new_content.splitlines()),
            deleted_lines=0,
        )

    return [changed[path] for path in sorted(changed)]
