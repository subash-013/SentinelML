"""SQLite foundations shared by the catalog and per-project databases.

One file per database, WAL journaling, incremental vacuum, idempotent migrations and a single
in-process writer lock per file, so dashboard reads never block writes and projects never block each other.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from sentinelml.errors import DatabaseError

CONNECT_TIMEOUT_SECONDS = 30


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_json_safe(value: Any) -> Any:
    """Convert numpy scalars to Python types and NaN/inf to None so the output is valid JSON."""
    if isinstance(value, dict):
        return {str(key): make_json_safe(entry) for key, entry in value.items()}
    if isinstance(value, (list, tuple)):
        return [make_json_safe(entry) for entry in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def to_json(value: Any) -> str:
    return json.dumps(make_json_safe(value))


def from_json(text: Optional[str], default: Any) -> Any:
    return json.loads(text) if text else default


class SqliteDatabase:
    """Base class: subclasses define MIGRATIONS as ordered (version, SQL script) pairs."""

    MIGRATIONS: Sequence[Tuple[int, str]] = ()
    REQUIRED_TABLES: Sequence[str] = ()

    def __init__(self, path: str | Path, auto_setup: bool = True):
        self.path = Path(path)
        self._write_lock = threading.Lock()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise DatabaseError(f"Cannot create database directory {self.path.parent}: {error}") from error
        if auto_setup:
            self.migrate()
        else:
            self._require_provisioned_schema()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        try:
            connection = sqlite3.connect(self.path, timeout=CONNECT_TIMEOUT_SECONDS)
        except sqlite3.Error as error:
            raise DatabaseError(f"Cannot open SQLite database {self.path}: {error}") from error
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise DatabaseError(f"SQLite operation failed on {self.path}: {error}") from error
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Serialised write transaction; everything inside commits or rolls back together."""
        with self._write_lock, self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    def read_all(self, sql: str, parameters: Sequence[Any] = ()) -> List[sqlite3.Row]:
        with self._connection() as connection:
            return connection.execute(sql, parameters).fetchall()

    def read_one(self, sql: str, parameters: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        with self._connection() as connection:
            return connection.execute(sql, parameters).fetchone()

    def write(self, sql: str, parameters: Sequence[Any] = ()) -> int:
        """Run one write statement; returns the last inserted row id."""
        with self.transaction() as connection:
            return connection.execute(sql, parameters).lastrowid

    # ----- schema -----
    def migrate(self) -> int:
        """Apply pending migrations; safe to run any number of times. Returns the schema version."""
        with self._write_lock, self._connection() as connection:
            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if current_version == 0:
                # Must be set before the first table exists to take effect.
                connection.execute("PRAGMA auto_vacuum=INCREMENTAL")
            connection.execute("PRAGMA journal_mode=WAL")
            for version, statements in self.MIGRATIONS:
                if version > current_version:
                    connection.executescript(statements)
                    connection.execute(f"PRAGMA user_version = {version}")
                    current_version = version
        return current_version

    def _require_provisioned_schema(self) -> None:
        if not self.path.exists():
            raise DatabaseError(
                f"Database {self.path} does not exist. Set SENTINEL_DB_AUTO_SETUP=true (or run "
                "`python -m sentinelml setup`) to create it."
            )
        existing = {row["name"] for row in self.read_all("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [table for table in self.REQUIRED_TABLES if table not in existing]
        if missing:
            raise DatabaseError(
                f"Database {self.path} is missing table(s): {', '.join(missing)}. "
                "Set SENTINEL_DB_AUTO_SETUP=true (or run `python -m sentinelml setup`) to create them."
            )

    def size_bytes(self) -> int:
        """Database size including the write-ahead log."""
        total = 0
        for candidate in (self.path, self.path.with_name(self.path.name + "-wal")):
            try:
                total += candidate.stat().st_size
            except FileNotFoundError:
                continue
        return total

    def reclaim_space(self) -> None:
        with self._write_lock, self._connection() as connection:
            connection.execute("PRAGMA incremental_vacuum")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def row_to_dict(row: Optional[sqlite3.Row], json_columns: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert a row to a dict, decoding the given JSON columns (column -> default value)."""
    if row is None:
        return None
    record = dict(row)
    for column, default in json_columns.items():
        if column in record:
            record[column] = from_json(record[column], default)
    return record
