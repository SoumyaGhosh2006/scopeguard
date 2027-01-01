"""Unit tests for SQLite WAL schema initialization and atomic transactions."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scopeguard.storage import (
    DEFAULT_CACHE_RELPATH,
    EXPECTED_INDEXES,
    EXPECTED_TABLES,
    ScopeGuardCache,
)


def test_wal_pragmas_and_schema_tables_and_indexes(tmp_path: Path) -> None:
    db_path = tmp_path / DEFAULT_CACHE_RELPATH
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        journal_mode = cache.connection.execute("PRAGMA journal_mode;").fetchone()[0]
        synchronous = cache.connection.execute("PRAGMA synchronous;").fetchone()[0]
        foreign_keys = cache.connection.execute("PRAGMA foreign_keys;").fetchone()[0]

        assert journal_mode.lower() == "wal"
        assert synchronous == 1  # NORMAL
        assert foreign_keys == 1  # ON

        tables = {
            row[0]
            for row in cache.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        indexes = {
            row[0]
            for row in cache.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }

        assert tables == EXPECTED_TABLES
        assert indexes == EXPECTED_INDEXES

    assert db_path.is_file()


def test_initialize_schema_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()
        cache.initialize_schema()

        tables = {
            row[0]
            for row in cache.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == EXPECTED_TABLES


def test_primary_key_constraints_enforced(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        with cache.transaction() as conn:
            conn.execute(
                "INSERT INTO file_blobs (file_path, blob_sha, parsed_at) VALUES (?, ?, ?)",
                ("src/a.py", "sha1", 1.0),
            )
            conn.execute(
                "INSERT INTO ir_symbols (blob_sha, symbol_id, name, kind, file_path, "
                "start_line, end_line, loc, max_nesting, is_public, signature_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("sha1", "src/a.py::m::f", "f", "function", "src/a.py", 1, 5, 5, 1, 1, "h1"),
            )
            conn.execute(
                "INSERT INTO git_cochange (file_a, file_b, co_count, total_a, total_b) "
                "VALUES (?, ?, ?, ?, ?)",
                ("a.py", "b.py", 3, 4, 4),
            )
            conn.execute(
                "INSERT INTO violation_history (rule_id, file_path, count, last_seen) "
                "VALUES (?, ?, ?, ?)",
                ("SG-ASSERT-DEL", "tests/test_a.py", 1, 10.0),
            )

        with pytest.raises(sqlite3.IntegrityError):
            with cache.transaction() as conn:
                conn.execute(
                    "INSERT INTO file_blobs (file_path, blob_sha, parsed_at) VALUES (?, ?, ?)",
                    ("src/a.py", "sha2", 2.0),
                )

        with pytest.raises(sqlite3.IntegrityError):
            with cache.transaction() as conn:
                conn.execute(
                    "INSERT INTO ir_symbols (blob_sha, symbol_id, name, kind, file_path, "
                    "start_line, end_line, loc, max_nesting, is_public, signature_hash) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("sha1", "src/a.py::m::f", "f", "function", "src/a.py", 1, 5, 5, 1, 1, "h2"),
                )

        with pytest.raises(sqlite3.IntegrityError):
            with cache.transaction() as conn:
                conn.execute(
                    "INSERT INTO git_cochange (file_a, file_b, co_count, total_a, total_b) "
                    "VALUES (?, ?, ?, ?, ?)",
                    ("a.py", "b.py", 5, 6, 6),
                )

        with pytest.raises(sqlite3.IntegrityError):
            with cache.transaction() as conn:
                conn.execute(
                    "INSERT INTO violation_history (rule_id, file_path, count, last_seen) "
                    "VALUES (?, ?, ?, ?)",
                    ("SG-ASSERT-DEL", "tests/test_a.py", 2, 20.0),
                )


def test_transaction_rolls_back_on_exception_and_preserves_prior_commits(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "cache.db"
    with ScopeGuardCache(db_path) as cache:
        cache.initialize_schema()

        with cache.transaction() as conn:
            conn.execute(
                "INSERT INTO file_blobs (file_path, blob_sha, parsed_at) VALUES (?, ?, ?)",
                ("src/committed.py", "sha_ok", 1.0),
            )

        with pytest.raises(RuntimeError, match="boom"):
            with cache.transaction() as conn:
                conn.execute(
                    "INSERT INTO file_blobs (file_path, blob_sha, parsed_at) VALUES (?, ?, ?)",
                    ("src/rolled_back.py", "sha_bad", 2.0),
                )
                raise RuntimeError("boom")

        rows = cache.connection.execute(
            "SELECT file_path, blob_sha FROM file_blobs ORDER BY file_path"
        ).fetchall()
        assert [(row["file_path"], row["blob_sha"]) for row in rows] == [
            ("src/committed.py", "sha_ok")
        ]
        assert not cache.connection.in_transaction
