"""Safe Git subprocess runner, checkpointing, rollback, and diff reader."""

from scopeguard.git_ops.checkpoint import (
    create_checkpoint,
    read_rollback_log,
    rollback_checkpoint,
)
from scopeguard.git_ops.diff import collect_changed_files
from scopeguard.git_ops.runner import GitOpsError, run_git

__all__ = [
    "GitOpsError",
    "collect_changed_files",
    "create_checkpoint",
    "read_rollback_log",
    "rollback_checkpoint",
    "run_git",
]
