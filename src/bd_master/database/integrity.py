"""Read-only integrity checks for persisted SQLite application state."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from bd_master.database.backup import _fd_path, _open_regular_file


def verify_sqlite_state(database_path: str | Path) -> dict:
    """Check SQLite structural integrity and foreign-key consistency read-only.

    Open the database through a no-follow file descriptor rather than checking
    path components and subsequently reopening a resolved pathname. The latter
    leaves a time-of-check/time-of-use window in which a path component could
    be replaced with a symlink.
    """
    try:
        parent_fd, database_fd, _, absolute = _open_regular_file(database_path)
    except NotADirectoryError as exc:
        # On Linux, opening a symlinked directory with O_NOFOLLOW|O_DIRECTORY
        # reports ENOTDIR rather than ELOOP. Normalize this fail-closed path
        # rejection into the verifier's documented unsafe-path error.
        raise ValueError(
            "Database path contains a symbolic link or non-directory component"
        ) from exc
    connection = None
    try:
        uri = f"file:{_fd_path(database_fd)}?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True, timeout=10)
            integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
            foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        except sqlite3.DatabaseError as exc:
            return {
                "database": str(absolute),
                "status": "FAIL",
                "error": str(exc),
                "integrity_check": [],
                "foreign_key_violations": [],
                "read_only": True,
            }
        finally:
            if connection is not None:
                connection.close()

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
    finally:
        import os

        os.close(database_fd)
        os.close(parent_fd)

    # BD Master supports two persisted state families:
    # - the legacy company/evidence research database;
    # - the current identity-free token-project discovery database.
    # A token-only run must not be forced to create placeholder company/evidence
    # tables, because that would reintroduce the identity stage this workflow removed.
    if "token_discovery_candidates" in tables:
        required_tables = {"token_discovery_candidates"}
        schema_family = "TOKEN_PROJECT_DISCOVERY"
    else:
        required_tables = {"companies", "evidence"}
        schema_family = "LEGACY_COMPANY_RESEARCH"
    missing_tables = sorted(required_tables - tables)
    healthy = integrity == ["ok"] and not violations and not missing_tables
    return {
        "database": str(absolute),
        "status": "PASS" if healthy else "FAIL",
        "integrity_check": integrity,
        "foreign_key_violations": violations,
        "missing_required_tables": missing_tables,
        "schema_family": schema_family,
        "read_only": True,
    }
