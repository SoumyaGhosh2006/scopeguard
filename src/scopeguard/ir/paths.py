"""Cross-platform POSIX repo-relative path normalization."""

from __future__ import annotations

import posixpath
from pathlib import Path


def _is_absolute_any_os(raw_path: str) -> bool:
    """Return True for POSIX absolute paths and Windows drive/UNC paths."""
    return (
        raw_path.startswith("/")
        or raw_path.startswith("\\")
        or (len(raw_path) >= 2 and raw_path[0].isalpha() and raw_path[1] == ":")
    )


def normalize_repo_path(
    path: str | Path,
    repo_root: str | Path | None = None,
) -> str:
    """Normalize a file path to a POSIX repo-relative path without leading './'.

    Converts Windows backslashes to forward slashes on all operating systems,
    collapses duplicate slashes and dot segments, strips leading './', and
    rejects empty paths or paths escaping ``repo_root``.
    """
    raw = str(path).strip()
    if not raw:
        raise ValueError("Path must not be empty.")

    if repo_root is not None:
        root_str = str(repo_root).strip()
        if not root_str:
            raise ValueError("repo_root must not be empty.")

        if _is_absolute_any_os(raw) and _is_absolute_any_os(root_str):
            raw_posix = posixpath.normpath(raw.replace("\\", "/"))
            root_posix = posixpath.normpath(root_str.replace("\\", "/"))

            raw_cmp = raw_posix.lower() if len(raw_posix) >= 2 and raw_posix[1] == ":" else raw_posix
            root_cmp = root_posix.lower() if len(root_posix) >= 2 and root_posix[1] == ":" else root_posix

            root_prefix = root_cmp if root_cmp.endswith("/") else root_cmp + "/"
            if raw_cmp == root_cmp:
                return "."
            if raw_cmp.startswith(root_prefix):
                rel = raw_posix[len(root_prefix) :]
            else:
                raise ValueError(f"Path '{raw}' is outside repo_root '{root_str}'.")
        elif _is_absolute_any_os(raw):
            resolved_root = Path(root_str).resolve()
            resolved_path = Path(raw).resolve()
            try:
                rel = resolved_path.relative_to(resolved_root).as_posix()
            except ValueError as exc:
                raise ValueError(
                    f"Path '{raw}' is outside repo_root '{root_str}'."
                ) from exc
        else:
            rel = raw.replace("\\", "/")
    else:
        rel = raw.replace("\\", "/")

    normalized = posixpath.normpath(rel)

    while normalized.startswith("./"):
        normalized = normalized[2:]

    if normalized in ("", "."):
        return "."

    if normalized == ".." or normalized.startswith("../"):
        raise ValueError(f"Path '{raw}' escapes the repository root.")

    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise ValueError(
            f"Absolute path '{raw}' requires repo_root to compute a repo-relative path."
        )

    return normalized
