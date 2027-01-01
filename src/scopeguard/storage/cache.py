"""SQLite WAL connection manager, schema initializer, and FileIR/history cache."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from scopeguard.ir import (
    AssertionNode,
    FileIR,
    GuardNode,
    Language,
    ReferenceEdge,
    SymbolNode,
    normalize_repo_path,
)
from scopeguard.storage.schema import SCHEMA_STATEMENTS

DEFAULT_CACHE_RELPATH = Path(".scopeguard/cache.db")

_SUFFIX_TO_LANGUAGE: dict[str, Language] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "jsx",
}


def _infer_language(file_path: str) -> Language:
    return _SUFFIX_TO_LANGUAGE.get(Path(file_path).suffix.lower(), "python")


class ScopeGuardCache:
    """Manages ScopeGuard's local SQLite WAL cache database."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None lets transaction() manage BEGIN IMMEDIATE/COMMIT/ROLLBACK explicitly.
        self._conn = sqlite3.connect(
            self.db_path,
            timeout=5.0,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")

    @property
    def connection(self) -> sqlite3.Connection:
        """Expose the underlying sqlite3 connection."""
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a block inside an atomic BEGIN IMMEDIATE transaction."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def initialize_schema(self) -> None:
        """Create all required cache tables and blob_sha indexes idempotently."""
        with self.transaction() as conn:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)

    def has_blob(self, blob_sha: str) -> bool:
        """Return True if blob_sha is already cached (including empty files)."""
        for table in (
            "file_blobs",
            "ir_symbols",
            "ir_edges",
            "ir_guards",
            "ir_assertions",
        ):
            row = self._conn.execute(
                f"SELECT 1 FROM {table} WHERE blob_sha = ? LIMIT 1",
                (blob_sha,),
            ).fetchone()
            if row is not None:
                return True
        return False

    def get_file_ir(self, file_path: str, blob_sha: str) -> FileIR | None:
        """Reconstruct a frozen FileIR for blob_sha, or None on cache miss."""
        norm_path = normalize_repo_path(file_path)
        if not self.has_blob(blob_sha):
            return None

        symbol_rows = self._conn.execute(
            "SELECT symbol_id, name, kind, file_path, start_line, end_line, "
            "loc, max_nesting, is_public, signature_hash "
            "FROM ir_symbols WHERE blob_sha = ? ORDER BY symbol_id",
            (blob_sha,),
        ).fetchall()
        edge_rows = self._conn.execute(
            "SELECT source_id, target_id, kind, confidence "
            "FROM ir_edges WHERE blob_sha = ? "
            "ORDER BY source_id, target_id, kind, confidence",
            (blob_sha,),
        ).fetchall()
        guard_rows = self._conn.execute(
            "SELECT file_path, parent_symbol_id, kind, line "
            "FROM ir_guards WHERE blob_sha = ? "
            "ORDER BY file_path, line, parent_symbol_id, kind",
            (blob_sha,),
        ).fetchall()
        assertion_rows = self._conn.execute(
            "SELECT file_path, parent_symbol_id, kind, line, raw_tag "
            "FROM ir_assertions WHERE blob_sha = ? "
            "ORDER BY file_path, line, parent_symbol_id, kind, raw_tag",
            (blob_sha,),
        ).fetchall()

        return FileIR(
            file_path=norm_path,
            blob_sha=blob_sha,
            language=_infer_language(norm_path),
            symbols=tuple(
                SymbolNode(
                    id=row["symbol_id"],
                    name=row["name"],
                    kind=row["kind"],
                    file_path=row["file_path"],
                    start_line=row["start_line"],
                    end_line=row["end_line"],
                    loc=row["loc"],
                    max_nesting=row["max_nesting"],
                    is_public=bool(row["is_public"]),
                    signature_hash=row["signature_hash"],
                )
                for row in symbol_rows
            ),
            edges=tuple(
                ReferenceEdge(
                    source_id=row["source_id"],
                    target_id=row["target_id"],
                    kind=row["kind"],
                    confidence=row["confidence"],
                )
                for row in edge_rows
            ),
            guards=tuple(
                GuardNode(
                    file_path=row["file_path"],
                    parent_symbol_id=row["parent_symbol_id"],
                    kind=row["kind"],
                    line=row["line"],
                )
                for row in guard_rows
            ),
            assertions=tuple(
                AssertionNode(
                    file_path=row["file_path"],
                    parent_symbol_id=row["parent_symbol_id"],
                    kind=row["kind"],
                    line=row["line"],
                    raw_tag=row["raw_tag"],
                )
                for row in assertion_rows
            ),
        )

    def save_file_ir(self, file_ir: FileIR) -> None:
        """Atomically persist a FileIR keyed by blob_sha without duplicates."""
        norm_path = normalize_repo_path(file_ir.file_path)
        blob_sha = file_ir.blob_sha
        now = time.time()

        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO file_blobs (file_path, blob_sha, parsed_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(file_path) DO UPDATE SET "
                "blob_sha = excluded.blob_sha, parsed_at = excluded.parsed_at",
                (norm_path, blob_sha, now),
            )
            # Delete-then-insert keeps keyless ir_edges/guards/assertions idempotent.
            for table in ("ir_symbols", "ir_edges", "ir_guards", "ir_assertions"):
                conn.execute(f"DELETE FROM {table} WHERE blob_sha = ?", (blob_sha,))

            if file_ir.symbols:
                conn.executemany(
                    "INSERT INTO ir_symbols (blob_sha, symbol_id, name, kind, file_path, "
                    "start_line, end_line, loc, max_nesting, is_public, signature_hash) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            blob_sha,
                            sym.id,
                            sym.name,
                            sym.kind,
                            normalize_repo_path(sym.file_path),
                            sym.start_line,
                            sym.end_line,
                            sym.loc,
                            sym.max_nesting,
                            int(sym.is_public),
                            sym.signature_hash,
                        )
                        for sym in file_ir.symbols
                    ],
                )
            if file_ir.edges:
                conn.executemany(
                    "INSERT INTO ir_edges (blob_sha, source_id, target_id, kind, confidence) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        (blob_sha, edge.source_id, edge.target_id, edge.kind, edge.confidence)
                        for edge in file_ir.edges
                    ],
                )
            if file_ir.guards:
                conn.executemany(
                    "INSERT INTO ir_guards (blob_sha, file_path, parent_symbol_id, kind, line) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        (
                            blob_sha,
                            normalize_repo_path(guard.file_path),
                            guard.parent_symbol_id,
                            guard.kind,
                            guard.line,
                        )
                        for guard in file_ir.guards
                    ],
                )
            if file_ir.assertions:
                conn.executemany(
                    "INSERT INTO ir_assertions "
                    "(blob_sha, file_path, parent_symbol_id, kind, line, raw_tag) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (
                            blob_sha,
                            normalize_repo_path(assertion.file_path),
                            assertion.parent_symbol_id,
                            assertion.kind,
                            assertion.line,
                            assertion.raw_tag,
                        )
                        for assertion in file_ir.assertions
                    ],
                )

    def get_cached_blob_map(self) -> dict[str, str]:
        """Return mapping of normalized file_path -> last cached blob_sha."""
        rows = self._conn.execute(
            "SELECT file_path, blob_sha FROM file_blobs ORDER BY file_path"
        ).fetchall()
        return {row["file_path"]: row["blob_sha"] for row in rows}

    def upsert_git_file_stats(
        self,
        file_path: str,
        churn_ratio: float,
        bug_commits: int,
        last_commit_sha: str,
    ) -> None:
        """Insert or update Git churn and bug-frequency stats for a file."""
        norm_path = normalize_repo_path(file_path)
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO git_file_stats "
                "(file_path, churn_ratio, bug_commits, last_commit_sha) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(file_path) DO UPDATE SET "
                "churn_ratio = excluded.churn_ratio, "
                "bug_commits = excluded.bug_commits, "
                "last_commit_sha = excluded.last_commit_sha",
                (norm_path, churn_ratio, bug_commits, last_commit_sha),
            )

    def upsert_git_cochange(
        self,
        file_a: str,
        file_b: str,
        co_count: int,
        total_a: int,
        total_b: int,
    ) -> None:
        """Insert or update pairwise historical co-change counts."""
        norm_a = normalize_repo_path(file_a)
        norm_b = normalize_repo_path(file_b)
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO git_cochange (file_a, file_b, co_count, total_a, total_b) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(file_a, file_b) DO UPDATE SET "
                "co_count = excluded.co_count, "
                "total_a = excluded.total_a, "
                "total_b = excluded.total_b",
                (norm_a, norm_b, co_count, total_a, total_b),
            )

    def get_cochange_partners(
        self,
        file_path: str,
        min_ratio: float = 0.5,
        min_commits: int = 3,
    ) -> dict[str, float]:
        """Return partner -> coupling ratio meeting min_commits and >= min_ratio."""
        norm_path = normalize_repo_path(file_path)
        rows = self._conn.execute(
            "SELECT file_a, file_b, co_count, total_a, total_b "
            "FROM git_cochange WHERE file_a = ? OR file_b = ?",
            (norm_path, norm_path),
        ).fetchall()

        partners: dict[str, float] = {}
        for row in rows:
            co_count = row["co_count"]
            if co_count < min_commits:
                continue
            if row["file_a"] == norm_path:
                partner = row["file_b"]
                denom = row["total_a"]
            else:
                partner = row["file_a"]
                denom = row["total_b"]
            if denom <= 0:
                continue
            ratio = co_count / denom
            if ratio >= min_ratio:
                partners[partner] = ratio
        return dict(sorted(partners.items()))

    def record_violation(self, rule_id: str, file_path: str) -> None:
        """Increment recurring-mistake counter for (rule_id, file_path)."""
        norm_path = normalize_repo_path(file_path)
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO violation_history (rule_id, file_path, count, last_seen) "
                "VALUES (?, ?, 1, ?) "
                "ON CONFLICT(rule_id, file_path) DO UPDATE SET "
                "count = count + 1, last_seen = excluded.last_seen",
                (rule_id, norm_path, now),
            )

    def get_violation_count(self, rule_id: str, file_path: str) -> int:
        """Return recorded violation count for (rule_id, file_path), or 0."""
        norm_path = normalize_repo_path(file_path)
        row = self._conn.execute(
            "SELECT count FROM violation_history WHERE rule_id = ? AND file_path = ?",
            (rule_id, norm_path),
        ).fetchone()
        return int(row["count"]) if row is not None else 0

    def close(self) -> None:
        """Close the SQLite connection so Windows releases -wal/-shm locks."""
        self._conn.close()

    def __enter__(self) -> ScopeGuardCache:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
