"""Frozen Unified Intermediate Representation (IR) and CLI data contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SymbolKind = Literal[
    "repository",
    "package",
    "file",
    "text_file",
    "class",
    "function",
]
EdgeKind = Literal["contains", "calls", "imports", "extends"]
GuardKind = Literal[
    "null_check",
    "auth_check",
    "try_except",
    "type_guard",
    "validation",
]
AssertionKind = Literal[
    "assert",
    "expect",
    "pytest_raises",
    "skip_marker",
    "ignore_comment",
]
Language = Literal["python", "typescript", "tsx", "javascript", "jsx"]
ChangeStatus = Literal["added", "modified", "deleted", "renamed"]
Severity = Literal["BLOCK", "WARN"]
CheckStatus = Literal["PASS", "BLOCK"]
ExitCode = Literal[0, 1, 2]
ModeHint = Literal["preventive", "cleanup"]


@dataclass(frozen=True)
class SymbolNode:
    """Language-agnostic symbol definition extracted into the Unified IR."""

    id: str
    name: str
    kind: SymbolKind
    file_path: str
    start_line: int
    end_line: int
    loc: int
    max_nesting: int
    is_public: bool
    signature_hash: str


@dataclass(frozen=True)
class ReferenceEdge:
    """Directed structural or reference relationship between two SymbolNodes."""

    source_id: str
    target_id: str
    kind: EdgeKind
    confidence: float


@dataclass(frozen=True)
class GuardNode:
    """Protective guard construct (null/auth/try-except/type/validation check)."""

    file_path: str
    parent_symbol_id: str
    kind: GuardKind
    line: int


@dataclass(frozen=True)
class AssertionNode:
    """Test assertion, skip marker, or lint/type suppression comment."""

    file_path: str
    parent_symbol_id: str
    kind: AssertionKind
    line: int
    raw_tag: str


@dataclass(frozen=True)
class FileIR:
    """Parser output container holding all Unified IR nodes for a single file."""

    file_path: str
    blob_sha: str
    language: Language
    symbols: tuple[SymbolNode, ...] = ()
    edges: tuple[ReferenceEdge, ...] = ()
    guards: tuple[GuardNode, ...] = ()
    assertions: tuple[AssertionNode, ...] = ()


@dataclass(frozen=True)
class ChangedFile:
    """Git diff entry passed from git_ops/ to parsers/ and verifiers/."""

    file_path: str
    status: ChangeStatus
    old_path: str | None = None
    old_blob_sha: str | None = None
    new_blob_sha: str | None = None
    old_content: str | None = None
    new_content: str | None = None
    added_lines: int = 0
    deleted_lines: int = 0


@dataclass(frozen=True)
class Violation:
    """Single deterministic rule violation for internal JSON reporting."""

    rule_id: str
    severity: Severity
    file_path: str
    line: int
    symbol: str
    message: str
    suggested_action: str


@dataclass(frozen=True)
class AuditRouteFinding:
    """Tier 2 API route hygiene finding emitted by /scopeguard audit."""

    file_path: str
    line: int
    http_method: str
    route_path: str
    handler_symbol: str
    missing_checks: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckOutput:
    """Top-level machine-readable CLI payload serialized to stdout JSON."""

    status: CheckStatus
    exit_code: ExitCode
    mode_hint: ModeHint
    violations: list[Violation] = field(default_factory=list)
    route_findings: list[AuditRouteFinding] = field(default_factory=list)
    metrics: dict[str, float | int] = field(default_factory=dict)
