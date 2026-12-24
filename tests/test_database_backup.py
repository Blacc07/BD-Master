import sqlite3

import pytest

from bd_master.database.backup import (
    DatabaseIntegrityError,
    backup_database,
    verify_database,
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
