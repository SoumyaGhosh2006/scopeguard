"""SQLite schema DDL for ScopeGuard's content-addressed local cache."""

from __future__ import annotations

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "file_blobs",
        "ir_symbols",
        "ir_edges",
        "ir_guards",
        "ir_assertions",
        "git_cochange",
        "git_file_stats",
        "violation_history",
    }
)

EXPECTED_INDEXES: frozenset[str] = frozenset(
    {
        "idx_ir_edges_blob",
        "idx_ir_guards_blob",
        "idx_ir_assertions_blob",
    }
)

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS file_blobs (
        file_path TEXT PRIMARY KEY,
        blob_sha TEXT NOT NULL,
        parsed_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ir_symbols (
        blob_sha TEXT NOT NULL,
        symbol_id TEXT NOT NULL,
        name TEXT,
        kind TEXT,
        file_path TEXT,
        start_line INT,
        end_line INT,
        loc INT,
        max_nesting INT,
        is_public INT,
        signature_hash TEXT,
        PRIMARY KEY (blob_sha, symbol_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ir_edges (
        blob_sha TEXT NOT NULL,
        source_id TEXT,
        target_id TEXT,
        kind TEXT,
        confidence REAL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ir_edges_blob ON ir_edges(blob_sha)",
    """
    CREATE TABLE IF NOT EXISTS ir_guards (
        blob_sha TEXT NOT NULL,
        file_path TEXT,
        parent_symbol_id TEXT,
        kind TEXT,
        line INT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ir_guards_blob ON ir_guards(blob_sha)",
    """
    CREATE TABLE IF NOT EXISTS ir_assertions (
        blob_sha TEXT NOT NULL,
        file_path TEXT,
        parent_symbol_id TEXT,
        kind TEXT,
        line INT,
        raw_tag TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ir_assertions_blob ON ir_assertions(blob_sha)",
    """
    CREATE TABLE IF NOT EXISTS git_cochange (
        file_a TEXT,
        file_b TEXT,
        co_count INT,
        total_a INT,
        total_b INT,
        PRIMARY KEY (file_a, file_b)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS git_file_stats (
        file_path TEXT PRIMARY KEY,
        churn_ratio REAL,
        bug_commits INT,
        last_commit_sha TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS violation_history (
        rule_id TEXT,
        file_path TEXT,
        count INT,
        last_seen REAL,
        PRIMARY KEY (rule_id, file_path)
    )
    """,
)
