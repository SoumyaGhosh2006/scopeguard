"""Safe subprocess wrapper for Git commands in git_ops/."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path


class GitOpsError(RuntimeError):
    """Structured error raised when a Git subprocess fails or times out."""

    def __init__(
        self,
        command: Sequence[str],
        returncode: int | None,
        stderr: str,
        message: str | None = None,
    ) -> None:
        self.command = tuple(command)
        self.returncode = returncode
        self.stderr = stderr
        detail = message or f"git {' '.join(self.command)} failed (exit {returncode}): {stderr.strip()}"
        super().__init__(detail)


def run_git(
    args: Sequence[str],
    cwd: str | Path,
    timeout: int = 10,
) -> str:
    """Execute a Git command safely with shell=False and return stdout."""
    cmd = ["git", *args]
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise GitOpsError(args, None, str(exc), "git executable not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitOpsError(
            args,
            None,
            str(exc),
            f"git {' '.join(args)} timed out after {timeout}s",
        ) from exc

    if result.returncode != 0:
        raise GitOpsError(args, result.returncode, result.stderr)

    return result.stdout
