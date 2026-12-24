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


def backup_database_encrypted(
    source_path: str | Path,
    destination_path: str | Path,
    passphrase: str,
) -> dict:
    """Create an AES-256 GPG-encrypted backup and verify it before publication."""
    import shutil
    import subprocess

    if not passphrase or not passphrase.strip():
        raise ValueError("A non-empty backup encryption passphrase is required")
    gpg = shutil.which("gpg")
    if not gpg:
        raise RuntimeError("GPG is required for encrypted backups but was not found")

    source = Path(source_path).resolve()
    destination = Path(destination_path).resolve()
    if source == destination:
        raise ValueError("Backup destination must differ from the source database")
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix=".bd-master-backup-", dir=destination.parent,
    ) as workdir:
        work = Path(workdir)
        plaintext = work / "database.sqlite3"
        encrypted = work / "database.sqlite3.gpg"
        restored = work / "verification.sqlite3"

        backup_result = backup_database(source, plaintext)
        secret_input = passphrase.encode("utf-8") + b"\\n"
        try:
            subprocess.run(
                [
                    gpg, "--batch", "--yes", "--no-symkey-cache",
                    "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                    "--symmetric", "--cipher-algo", "AES256",
                    "--output", str(encrypted), str(plaintext),
                ],
                input=secret_input, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, check=True, timeout=90,
            )
            subprocess.run(
                [
                    gpg, "--batch", "--yes", "--no-symkey-cache",
                    "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                    "--decrypt", "--output", str(restored), str(encrypted),
                ],
                input=secret_input, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, check=True, timeout=90,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("GPG encryption or verification failed") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("GPG encryption or verification timed out") from exc

        verification = verify_database(restored)
        os.chmod(encrypted, 0o600)
        os.replace(encrypted, destination)

    return {
        "source": str(source),
        "backup": str(destination),
        "encryption": "GPG AES-256",
        "integrity": verification["integrity"],
        "foreign_key_violations": verification["foreign_key_violations"],
        "status": "ENCRYPTED_BACKUP_CREATED",
        "plaintext_temporary_removed": True,
        "source_backup_status": backup_result["status"],
    }
