"""Consistent SQLite backup and integrity verification utilities."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path


class DatabaseIntegrityError(RuntimeError):
    """A database or backup failed SQLite integrity validation."""


def verify_database(database_path: str | Path) -> dict:
    """Run SQLite integrity and foreign-key checks without modifying the database."""
    path = Path(database_path)
    if not path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {path}")
    uri = path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
        foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
    integrity = [row[0] for row in integrity_rows]
    if integrity != ["ok"] or foreign_key_rows:
        raise DatabaseIntegrityError(
            f"Database integrity failed: integrity={integrity!r}, foreign_key_violations={len(foreign_key_rows)}"
        )
    return {
        "database": str(path),
        "integrity": "ok",
        "foreign_key_violations": 0,
        "status": "HEALTHY",
    }


def backup_database(source_path: str | Path, destination_path: str | Path) -> dict:
    """Create a transactionally consistent SQLite backup and atomically publish it."""
    source = Path(source_path).resolve()
    destination = Path(destination_path).resolve()
    if source == destination:
        raise ValueError("Backup destination must differ from the source database")
    if not source.is_file():
        raise FileNotFoundError(f"Source database does not exist: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent,
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        source_uri = source.as_uri() + "?mode=ro"
        with sqlite3.connect(source_uri, uri=True) as source_connection:
            with sqlite3.connect(temporary) as backup_connection:
                source_connection.backup(backup_connection)
                integrity = backup_connection.execute("PRAGMA integrity_check").fetchall()
                foreign_keys = backup_connection.execute("PRAGMA foreign_key_check").fetchall()
                if [row[0] for row in integrity] != ["ok"] or foreign_keys:
                    raise DatabaseIntegrityError(
                        "Created backup failed integrity or foreign-key validation"
                    )
        os.replace(temporary, destination)
        return {
            "source": str(source),
            "backup": str(destination),
            "integrity": "ok",
            "foreign_key_violations": 0,
            "status": "BACKUP_CREATED",
        }
    finally:
        if temporary.exists():
            temporary.unlink()
