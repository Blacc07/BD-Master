import os

import pytest

from bd_master.database.backup import (
    _fsync_published_file,
    backup_database,
)
from bd_master.database.repository import SQLiteRepository


def test_backup_flushes_snapshot_and_destination_directory(tmp_path, monkeypatch):
    source = tmp_path / "source.sqlite3"
    destination = tmp_path / "backup.sqlite3"
    SQLiteRepository(source)
    calls = []
    real_fsync = os.fsync

    def tracking_fsync(fd):
        calls.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr("bd_master.database.backup.os.fsync", tracking_fsync)
    result = backup_database(source, destination)

    assert result["status"] == "BACKUP_CREATED"
    assert destination.exists()
    # One flush for the completed snapshot and one for the published directory entry.
    assert len(calls) >= 2


def test_fsync_published_file_rejects_symlink(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(b"protected")
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(OSError):
            _fsync_published_file(parent_fd, "link")
    finally:
        os.close(parent_fd)
    assert target.read_bytes() == b"protected"


def test_encrypted_backup_and_restore_flush_artifacts_and_directories(tmp_path, monkeypatch):
    import shutil

    from bd_master.database.backup import (
        backup_database_encrypted,
        restore_database_encrypted,
    )

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    restored = tmp_path / "restored.sqlite3"
    SQLiteRepository(source)
    calls = []
    real_fsync = os.fsync

    def tracking_fsync(fd):
        calls.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr("bd_master.database.backup.os.fsync", tracking_fsync)
    backup_database_encrypted(source, encrypted, "durability-secret")
    backup_calls = len(calls)
    assert backup_calls >= 4
    restore_database_encrypted(encrypted, restored, "durability-secret")
    assert len(calls) >= backup_calls + 2
    assert restored.exists()
