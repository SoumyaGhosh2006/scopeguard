"""Content-addressed SQLite WAL cache storage."""

from scopeguard.storage.cache import DEFAULT_CACHE_RELPATH, ScopeGuardCache
from scopeguard.storage.schema import (
    EXPECTED_INDEXES,
    EXPECTED_TABLES,
    SCHEMA_STATEMENTS,
)

__all__ = [
    "DEFAULT_CACHE_RELPATH",
    "EXPECTED_INDEXES",
    "EXPECTED_TABLES",
    "SCHEMA_STATEMENTS",
    "ScopeGuardCache",
]
