"""Read-only integrity checks for persisted SQLite application state."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def verify_sqlite_state(database_path: str | Path) -> dict:
    """Check SQLite structural integrity and foreign-key consistency read-only."""
    supplied = Path(database_path)
    absolute = Path(os.path.abspath(supplied))
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current = current / component
        if current.is_symlink():
            raise ValueError("Database path must not contain a symbolic link")
    path = absolute.resolve(strict=True)
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database does not exist: {path}")

    uri = f"{path.as_uri()}?mode=ro"
    connection = None
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=10)
        integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
        foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        integrity = [row[0] for row in integrity_rows]
        violations = [
            {
                "table": row[0],
                "rowid": row[1],
                "parent": row[2],
                "fkid": row[3],
            }
            for row in foreign_key_rows
        ]
    except sqlite3.DatabaseError as exc:
        return {
            "database": str(path),
            "status": "FAIL",
            "error": str(exc),
            "integrity_check": [],
            "foreign_key_violations": [],
            "read_only": True,
        }
    finally:
        if connection is not None:
            connection.close()

    required_tables = {"companies", "evidence"}
    missing_tables = sorted(required_tables - tables)
    healthy = integrity == ["ok"] and not violations and not missing_tables
    return {
        "database": str(path),
        "status": "PASS" if healthy else "FAIL",
        "integrity_check": integrity,
        "foreign_key_violations": violations,
        "missing_required_tables": missing_tables,
        "read_only": True,
    }
