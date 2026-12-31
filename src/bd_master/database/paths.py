"""Fail-closed validation of protected production SQLite state paths."""
from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path
from urllib.parse import quote


def validate_protected_database_path(database_path: str) -> str:
    """Require an existing private BD Master database before privileged services open it."""
    path = Path(database_path)
    absolute = Path(os.path.abspath(path))
    if not path.is_absolute() or path != absolute:
        raise RuntimeError("BD_MASTER_DB_PATH must be a normalized absolute path")
    try:
        parent = path.parent
        if not parent.is_dir() or parent.resolve(strict=True) != parent:
            raise RuntimeError("BD_MASTER_DB_PATH parent must be an existing non-symlink directory")
        parent_metadata = os.stat(parent, follow_symlinks=False)
        if (not stat.S_ISDIR(parent_metadata.st_mode)
                or parent_metadata.st_uid != os.geteuid()
                or parent_metadata.st_mode & 0o022):
            raise RuntimeError("SQLite state directory must be service-owned and not group/world writable")
        try:
            database_metadata = os.lstat(path)
        except FileNotFoundError:
            raise RuntimeError("BD_MASTER_DB_PATH must point to an existing restored SQLite database") from None
        if (not stat.S_ISREG(database_metadata.st_mode) or database_metadata.st_nlink != 1
                or database_metadata.st_uid != os.geteuid()
                or database_metadata.st_mode & 0o077 or database_metadata.st_size < 1):
            raise RuntimeError("SQLite database must be a non-empty private service-owned regular file")
        for candidate in (
            Path(f"{path}-wal"), Path(f"{path}-shm"), Path(f"{path}-journal"),
        ):
            try:
                metadata = os.lstat(candidate)
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                    or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
                raise RuntimeError("SQLite sidecars must be private service-owned regular files")
        database_uri = f"file:{quote(str(path), safe='/')}?mode=ro"
        try:
            with sqlite3.connect(database_uri, uri=True) as connection:
                integrity = [row[0] for row in connection.execute("PRAGMA quick_check(1)")]
                foreign_key_violations = list(connection.execute("PRAGMA foreign_key_check"))
                tables = {
                    row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
        except sqlite3.DatabaseError:
            raise RuntimeError("BD_MASTER_DB_PATH is not a readable SQLite database") from None
        legacy_schema = {"companies", "evidence"}.issubset(tables)
        token_columns = set()
        if "token_discovery_candidates" in tables:
            try:
                with sqlite3.connect(database_uri, uri=True) as schema_connection:
                    token_columns = {
                        row[1] for row in schema_connection.execute(
                            "PRAGMA table_info(token_discovery_candidates)"
                        )
                    }
            except sqlite3.DatabaseError:
                token_columns = set()
        token_schema = {
            "chain_id", "token_address", "signals_json", "source_urls_json",
            "market_observations_json", "review_status", "qualification_usable",
        }.issubset(token_columns)
        if integrity != ["ok"] or foreign_key_violations or not (legacy_schema or token_schema):
            raise RuntimeError("BD_MASTER_DB_PATH is not an intact supported BD Master state database")
    except OSError:
        raise RuntimeError("BD_MASTER_DB_PATH could not be safely inspected") from None
    return str(path)
