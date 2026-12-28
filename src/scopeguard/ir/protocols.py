"""Lightweight typing.Protocol interfaces for ScopeGuard module boundaries."""

from __future__ import annotations

from typing import Protocol

from scopeguard.ir.models import ChangedFile, CheckOutput, FileIR, Violation


class ParserProtocol(Protocol):
    """Language frontend converting source text into a FileIR container."""

    def parse_file(self, file_path: str, content: str, blob_sha: str) -> FileIR: ...


class CacheStoreProtocol(Protocol):
    """Content-addressed SQLite cache keyed by Git blob SHA."""

    def get_file_ir(self, blob_sha: str) -> FileIR | None: ...

    def put_file_ir(self, file_ir: FileIR) -> None: ...

    def record_violation(self, rule_id: str, file_path: str) -> None: ...


class GraphEngineProtocol(Protocol):
    """Incremental dependency graph supporting Reverse BFS and PageRank."""

    def update_files(self, file_irs: list[FileIR]) -> None: ...

    def reverse_bfs(self, symbol_ids: list[str], max_hops: int = 3) -> set[str]: ...

    def pagerank_scores(self) -> dict[str, float]: ...


class HistoryMinerProtocol(Protocol):
    """Offline Git history miner providing churn, bug frequency, and co-changes."""

    def get_cochanges(self, file_path: str) -> dict[str, float]: ...

    def get_file_churn(self, file_path: str) -> float: ...

    def get_bug_frequency(self, file_path: str) -> int: ...


class VerifierProtocol(Protocol):
    """Deterministic diff verifier emitting canonical Violation records."""

    def verify(
        self,
        changed_files: list[ChangedFile],
        task: str,
    ) -> list[Violation]: ...


class ReporterProtocol(Protocol):
    """Formatter converting a CheckOutput payload into serialized output."""

    def format_output(self, output: CheckOutput) -> str: ...
