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

    legacy_schema = {"companies", "evidence"}.issubset(tables)
    token_columns = {
        row[1] for row in sqlite3.connect(":memory:").execute("PRAGMA table_info(token_discovery_candidates)")
    } if False else set()
    # A token-led deployment intentionally stores review-only project candidates
    # without creating legal-company or qualification-evidence records.
    if "token_discovery_candidates" in tables:
        try:
            schema_connection = sqlite3.connect(f"file:{_fd_path(database_fd)}?mode=ro", uri=True)
            token_columns = {
                row[1] for row in schema_connection.execute(
                    "PRAGMA table_info(token_discovery_candidates)"
                )
            }
        finally:
            schema_connection.close()
    token_schema = {
        "chain_id", "token_address", "signals_json", "source_urls_json",
        "market_observations_json", "review_status", "qualification_usable",
    }.issubset(token_columns)
    schema_profile = (
        "company_evidence" if legacy_schema else
        "token_project_discovery" if token_schema else "unknown"
    )
    missing_tables = [] if schema_profile != "unknown" else ["supported BD Master schema"]
    healthy = integrity == ["ok"] and not violations and not missing_tables
    return {
        "database": str(absolute),
        "status": "PASS" if healthy else "FAIL",
        "integrity_check": integrity,
        "foreign_key_violations": violations,
        "missing_required_tables": missing_tables,
        "schema_profile": schema_profile,
        "read_only": True,
    }
