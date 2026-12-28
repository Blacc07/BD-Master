import sqlite3

import pytest

from bd_master.database.backup import (
    DatabaseIntegrityError,
    backup_database,
    verify_database,
    backup_database_encrypted,
    restore_database_encrypted,
    plan_backup_retention,
)
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company


def test_online_backup_is_integrity_checked_and_restores_company_data(tmp_path):
    source = tmp_path / "live.sqlite3"
    destination = tmp_path / "backups" / "snapshot.sqlite3"
    repo = SQLiteRepository(source)
    company = Company("Backup Acceptance Company", "https://backup.example")
    repo.save_company(company, actor="backup-test")

    result = backup_database(source, destination)

    assert result["status"] == "BACKUP_CREATED"
    assert result["integrity"] == "ok"
    assert result["foreign_key_violations"] == 0
    assert verify_database(destination)["status"] == "HEALTHY"

    restored = SQLiteRepository(destination)
    companies = restored.list_companies()
    assert len(companies) == 1
    assert companies[0]["company_id"] == company.company_id
    assert companies[0]["name"] == "Backup Acceptance Company"


def test_online_backup_replaces_existing_destination_atomically(tmp_path):
    source = tmp_path / "source.sqlite3"
    destination = tmp_path / "backup.sqlite3"
    repo = SQLiteRepository(source)
    repo.save_company(Company("Current Company", "https://current.example"), actor="test")
    destination.write_bytes(b"old incomplete backup")

    result = backup_database(source, destination)

    assert result["status"] == "BACKUP_CREATED"
    assert verify_database(destination)["status"] == "HEALTHY"


def test_backup_rejects_same_source_and_destination(tmp_path):
    source = tmp_path / "same.sqlite3"
    SQLiteRepository(source)
    with pytest.raises(ValueError, match="differ"):
        backup_database(source, source)


def test_backup_rejects_missing_source_without_creating_destination(tmp_path):
    destination = tmp_path / "backup.sqlite3"
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "missing.sqlite3", destination)
    assert not destination.exists()


def test_integrity_check_rejects_corrupt_database(tmp_path):
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a SQLite database")
    with pytest.raises(sqlite3.DatabaseError):
        verify_database(corrupt)


def test_backup_rejects_database_with_foreign_key_violations(tmp_path):
    source = tmp_path / "broken.sqlite3"
    SQLiteRepository(source)
    with sqlite3.connect(source) as connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute(
            "INSERT INTO evidence(company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence) "
            "VALUES('missing-company','market_making_hft','test','https://source.example','claim','excerpt','2026-12-24T00:00:00+00:00',0.5)"
        )
    with pytest.raises(DatabaseIntegrityError, match="integrity"):
        backup_database(source, tmp_path / "bad-backup.sqlite3")


def test_encrypted_backup_round_trip_verifies_sqlite_and_contains_no_plaintext(tmp_path):
    import shutil
    import subprocess

    from bd_master.database.backup import backup_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "live.sqlite3"
    destination = tmp_path / "backups" / "snapshot.sqlite3.gpg"
    repo = SQLiteRepository(source)
    company = Company("Encrypted Backup Acceptance", "https://encrypted-backup.example")
    repo.save_company(company, actor="backup-test")

    result = backup_database_encrypted(source, destination, "test-only-passphrase")

    assert result["status"] == "ENCRYPTED_BACKUP_CREATED"
    assert result["encryption"] == "GPG AES-256"
    assert result["integrity"] == "ok"
    assert result["plaintext_temporary_removed"] is True
    assert destination.exists()
    assert destination.read_bytes()[:16] != b"SQLite format 3\x00"

    restored = tmp_path / "restored.sqlite3"
    decrypt_result = subprocess.run(
        [
            shutil.which("gpg"), "--batch", "--yes", "--no-symkey-cache",
            "--pinentry-mode", "loopback", "--passphrase-fd", "0",
            "--decrypt", "--output", str(restored), str(destination),
        ],
        input=b"test-only-passphrase\n", check=False,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
    )
    assert decrypt_result.returncode == 0, decrypt_result.stderr.decode("utf-8", errors="replace")
    assert verify_database(restored)["status"] == "HEALTHY"
    assert SQLiteRepository(restored).list_companies()[0]["company_id"] == company.company_id


@pytest.mark.parametrize("passphrase", ["bad\\nsecret", "bad\\rsecret", "bad\\r\\nsecret", "bad\\x00secret"])
def test_encrypted_backup_rejects_multiline_passphrase_before_creating_output(tmp_path, passphrase):
    from bd_master.database.backup import backup_database_encrypted

    source = tmp_path / "live.sqlite3"
    destination = tmp_path / "snapshot.gpg"
    SQLiteRepository(source)

    with pytest.raises(ValueError, match="must not contain newline"):
        backup_database_encrypted(source, destination, passphrase)

    assert not destination.exists()


@pytest.mark.parametrize("passphrase", ["bad\\nsecret", "bad\\rsecret", "bad\\r\\nsecret", "bad\\x00secret"])
def test_encrypted_restore_rejects_multiline_passphrase_before_opening_paths(tmp_path, passphrase):
    from bd_master.database.backup import restore_database_encrypted

    destination = tmp_path / "restored.sqlite3"

    with pytest.raises(ValueError, match="must not contain newline"):
        restore_database_encrypted(
            tmp_path / "not-opened.gpg", destination, passphrase,
        )

    assert not destination.exists()


def test_encrypted_backup_requires_nonempty_passphrase(tmp_path):
    from bd_master.database.backup import backup_database_encrypted

    source = tmp_path / "live.sqlite3"
    SQLiteRepository(source)
    with pytest.raises(ValueError, match="passphrase"):
        backup_database_encrypted(source, tmp_path / "snapshot.gpg", "")


def test_encrypted_restore_verifies_and_recovers_database(tmp_path):
    import shutil
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.sqlite3.gpg"
    destination = tmp_path / "restore" / "restored.sqlite3"
    repo = SQLiteRepository(source)
    company = Company("Restore Acceptance Company", "https://restore.example")
    repo.save_company(company, actor="restore-test")
    backup_database_encrypted(source, encrypted, "restore-test-secret")

    result = restore_database_encrypted(encrypted, destination, "restore-test-secret")

    assert result["status"] == "DATABASE_RESTORED"
    assert result["integrity"] == "ok"
    assert result["overwrote_existing_destination"] is False
    restored = SQLiteRepository(destination)
    assert restored.list_companies()[0]["company_id"] == company.company_id


def test_encrypted_restore_refuses_to_overwrite_existing_database(tmp_path):
    import shutil
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    destination = tmp_path / "existing.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "restore-test-secret")
    destination.write_bytes(b"keep this existing file")

    with pytest.raises(FileExistsError, match="overwrite=True"):
        restore_database_encrypted(encrypted, destination, "restore-test-secret")
    assert destination.read_bytes() == b"keep this existing file"


def test_encrypted_restore_wrong_passphrase_does_not_publish_database(tmp_path):
    import shutil
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    destination = tmp_path / "restored.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "correct-secret")

    with pytest.raises(RuntimeError, match="could not be decrypted"):
        restore_database_encrypted(encrypted, destination, "incorrect-secret")
    assert not destination.exists()


def test_wrong_passphrase_preserves_existing_restore_destination(tmp_path):
    import shutil
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    destination = tmp_path / "existing.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "correct-secret")
    sentinel = b"preserve-existing-database"
    destination.write_bytes(sentinel)

    with pytest.raises(RuntimeError, match="could not be decrypted"):
        restore_database_encrypted(
            encrypted, destination, "incorrect-secret", overwrite=True,
        )

    assert destination.read_bytes() == sentinel


def test_backup_retention_defaults_to_preview_and_preserves_latest(tmp_path):
    import os
    from bd_master.database.backup import plan_backup_retention

    now = 2_000_000_000
    old_names = [f"bd-master-{index}.sqlite3.gpg" for index in range(5)]
    for index, name in enumerate(old_names):
        path = tmp_path / name
        path.write_bytes(b"encrypted-placeholder")
        os.utime(path, (now - (60 - index) * 86400, now - (60 - index) * 86400))
    recent = tmp_path / "bd-master-recent.sqlite3.gpg"
    recent.write_bytes(b"recent")
    os.utime(recent, (now - 2 * 86400, now - 2 * 86400))
    unrelated = tmp_path / "other.sqlite3.gpg"
    unrelated.write_bytes(b"unrelated")

    result = plan_backup_retention(
        tmp_path, retain_days=30, keep_latest=2, now=now,
    )

    assert result["mode"] == "PREVIEW"
    assert result["directory"] == str(tmp_path)
    assert result["candidate_count"] == 6
    assert result["expired_count"] == 4
    assert len(result["would_remove"]) == 4
    assert result["removed"] == []
    assert all((tmp_path / name).exists() for name in old_names)
    assert unrelated.exists()


def test_backup_retention_apply_removes_only_expired_matching_files(tmp_path):
    import os
    from bd_master.database.backup import plan_backup_retention

    now = 2_000_000_000
    old_paths = []
    for index in range(4):
        path = tmp_path / f"bd-master-old-{index}.sqlite3.gpg"
        path.write_bytes(b"backup")
        timestamp = now - (50 + index) * 86400
        os.utime(path, (timestamp, timestamp))
        old_paths.append(path)
    recent = tmp_path / "bd-master-new.sqlite3.gpg"
    recent.write_bytes(b"recent")
    timestamp = now - 3 * 86400
    os.utime(recent, (timestamp, timestamp))
    unrelated = tmp_path / "bd-master-not-a-backup.txt"
    unrelated.write_bytes(b"keep")

    result = plan_backup_retention(
        tmp_path, retain_days=30, keep_latest=2, now=now, apply=True,
    )

    assert result["mode"] == "APPLY"
    assert len(result["removed"]) == 3
    assert sum(path.exists() for path in old_paths) == 1
    assert recent.exists()
    assert unrelated.exists()


def test_backup_retention_ignores_symlinks_and_rejects_unsafe_options(tmp_path):
    from bd_master.database.backup import plan_backup_retention

    target = tmp_path / "outside.sqlite3.gpg"
    target.write_bytes(b"do not touch")
    link = tmp_path / "bd-master-link.sqlite3.gpg"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    result = plan_backup_retention(tmp_path, apply=True)
    assert result["candidate_count"] == 0
    assert target.exists()

    with pytest.raises(ValueError, match="at least 1"):
        plan_backup_retention(tmp_path, retain_days=0)
    with pytest.raises(ValueError, match="simple filename"):
        plan_backup_retention(tmp_path, prefix="../")


def test_backup_and_verification_reject_symlink_paths_without_touching_targets(tmp_path):
    source = tmp_path / "source.sqlite3"
    SQLiteRepository(source)
    target = tmp_path / "important.sqlite3"
    target.write_bytes(b"preserve this target")
    backup_link = tmp_path / "backup.sqlite3"
    try:
        backup_link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link"):
        backup_database(source, backup_link)
    with pytest.raises(ValueError, match="symbolic link"):
        verify_database(backup_link)
    assert target.read_bytes() == b"preserve this target"
    assert backup_link.is_symlink()


def test_encrypted_backup_and_restore_reject_symlink_sources_and_destinations(tmp_path):
    import shutil
    from bd_master.database.backup import (
        backup_database_encrypted,
        restore_database_encrypted,
    )

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    SQLiteRepository(source)
    encrypted = tmp_path / "backup.gpg"
    backup_database_encrypted(source, encrypted, "symlink-test-secret")

    target = tmp_path / "important.gpg"
    target.write_bytes(b"preserve this encrypted target")
    encrypted_link = tmp_path / "encrypted-link.gpg"
    destination_link = tmp_path / "destination-link.sqlite3"
    try:
        encrypted_link.symlink_to(encrypted)
        destination_link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link"):
        restore_database_encrypted(encrypted_link, tmp_path / "restored.sqlite3", "symlink-test-secret")
    with pytest.raises(ValueError, match="symbolic link"):
        restore_database_encrypted(
            encrypted, destination_link, "symlink-test-secret", overwrite=True,
        )
    with pytest.raises(ValueError, match="symbolic link"):
        backup_database_encrypted(source, encrypted_link, "symlink-test-secret")
    assert target.read_bytes() == b"preserve this encrypted target"
    assert encrypted_link.is_symlink()
    assert destination_link.is_symlink()


def test_encrypted_restore_does_not_overwrite_destination_created_during_decryption(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    destination = tmp_path / "restore-race.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "restore-race-secret")

    original_run = subprocess.run

    def create_destination_after_decryption(args, **kwargs):
        result = original_run(args, **kwargs)
        if "--decrypt" in args and "--output" in args:
            destination.write_bytes(b"created concurrently; preserve me")
        return result

    monkeypatch.setattr(subprocess, "run", create_destination_after_decryption)
    with pytest.raises(FileExistsError, match="already exists"):
        restore_database_encrypted(encrypted, destination, "restore-race-secret")

    assert destination.read_bytes() == b"created concurrently; preserve me"


def test_backup_restore_reject_parent_symlink_and_dotdot_paths(tmp_path):
    from bd_master.database.backup import backup_database, verify_database

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    source = real_dir / "source.sqlite3"
    SQLiteRepository(source)

    linked_parent = tmp_path / "linked"
    try:
        linked_parent.symlink_to(real_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(OSError):
        verify_database(linked_parent / "source.sqlite3")
    with pytest.raises(OSError):
        backup_database(source, linked_parent / "backup.sqlite3")
    with pytest.raises(ValueError, match="parent-directory traversal"):
        verify_database(tmp_path / ".." / "outside.sqlite3")
    assert not (real_dir / "backup.sqlite3").exists()


def test_encrypted_restore_does_not_follow_destination_symlink_created_during_decryption(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from bd_master.database.backup import backup_database_encrypted, restore_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.gpg"
    destination = tmp_path / "restore-race.sqlite3"
    protected = tmp_path / "protected.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "restore-race-secret")
    protected.write_bytes(b"protected data")

    original_run = subprocess.run

    def insert_symlink_after_decryption(args, **kwargs):
        result = original_run(args, **kwargs)
        if "--decrypt" in args and "--output" in args:
            destination.symlink_to(protected)
        return result

    monkeypatch.setattr(subprocess, "run", insert_symlink_after_decryption)
    with pytest.raises(FileExistsError, match="already exists"):
        restore_database_encrypted(encrypted, destination, "restore-race-secret")

    assert destination.is_symlink()
    assert protected.read_bytes() == b"protected data"


def test_backup_retention_rejects_symlinked_directory_without_deleting_targets(tmp_path):
    import os
    from bd_master.database.backup import plan_backup_retention

    real_directory = tmp_path / "real-backups"
    real_directory.mkdir()
    protected = real_directory / "bd-master-old.sqlite3.gpg"
    protected.write_bytes(b"preserve")
    timestamp = 2_000_000_000 - 60 * 86400
    os.utime(protected, (timestamp, timestamp))
    linked_directory = tmp_path / "linked-backups"
    try:
        linked_directory.symlink_to(real_directory, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(OSError):
        plan_backup_retention(
            linked_directory, retain_days=30, keep_latest=1,
            now=2_000_000_000, apply=True,
        )
    assert protected.read_bytes() == b"preserve"


def test_backup_retention_rejects_parent_traversal(tmp_path):
    from bd_master.database.backup import plan_backup_retention

    with pytest.raises(ValueError, match="parent-directory traversal"):
        plan_backup_retention(tmp_path / ".." / "outside")


def test_backup_retention_skips_file_replaced_after_planning(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace
    from bd_master.database.backup import plan_backup_retention

    now = 2_000_000_000
    target = tmp_path / "bd-master-old.sqlite3.gpg"
    target.write_bytes(b"do not delete replacement")
    old = now - 60 * 86400
    os.utime(target, (old, old))
    newer = tmp_path / "bd-master-newer.sqlite3.gpg"
    newer.write_bytes(b"keep latest")
    newer_timestamp = now - 50 * 86400
    os.utime(newer, (newer_timestamp, newer_timestamp))
    real_stat = os.stat
    calls = 0

    def changing_stat(path, *args, **kwargs):
        nonlocal calls
        info = real_stat(path, *args, **kwargs)
        if path == target.name and kwargs.get("dir_fd") is not None:
            calls += 1
            if calls == 2:
                return SimpleNamespace(
                    st_mode=info.st_mode, st_mtime=info.st_mtime,
                    st_size=info.st_size, st_dev=info.st_dev,
                    st_ino=info.st_ino + 1,
                )
        return info

    monkeypatch.setattr("bd_master.database.backup.os.stat", changing_stat)
    result = plan_backup_retention(
        tmp_path, retain_days=30, keep_latest=1, now=now, apply=True,
    )

    assert result["removed"] == []
    assert result["skipped_changed"] == [target.name]
    assert target.read_bytes() == b"do not delete replacement"
