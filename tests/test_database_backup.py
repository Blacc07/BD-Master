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
