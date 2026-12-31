"""SQLite WAL connection manager, schema initializer, and atomic transactions."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from scopeguard.storage.schema import SCHEMA_STATEMENTS

DEFAULT_CACHE_RELPATH = Path(".scopeguard/cache.db")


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

    def close(self) -> None:
        """Close the SQLite connection so Windows releases -wal/-shm locks."""
        self._conn.close()

    def __enter__(self) -> ScopeGuardCache:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
