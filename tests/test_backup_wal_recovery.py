"""SQLite WAL-mode backup consistency regressions."""

import sqlite3

from bd_master.database.backup import backup_database, verify_database


def test_online_backup_includes_committed_wal_frames(tmp_path):
    source = tmp_path / "wal-live.sqlite3"
    destination = tmp_path / "backup" / "wal-snapshot.sqlite3"

    connection = sqlite3.connect(source)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE wal_acceptance (value TEXT NOT NULL)")
        connection.execute("INSERT INTO wal_acceptance VALUES ('committed-in-wal')")
        connection.commit()

        # Keep the writer connection open so the WAL remains present while
        # backup_database opens its independent, read-only source connection.
        assert source.with_name(source.name + "-wal").exists()
        result = backup_database(source, destination)
        assert result["status"] == "BACKUP_CREATED"
        assert verify_database(destination)["status"] == "HEALTHY"

        with sqlite3.connect(destination) as restored:
            values = restored.execute("SELECT value FROM wal_acceptance").fetchall()
        assert values == [("committed-in-wal",)]
    finally:
        connection.close()


def test_failed_backup_does_not_replace_existing_destination(tmp_path):
    source = tmp_path / "not-a-database.sqlite3"
    source.write_bytes(b"not sqlite")
    destination = tmp_path / "existing-backup.sqlite3"
    sentinel = b"preserve-existing-backup"
    destination.write_bytes(sentinel)

    try:
        backup_database(source, destination)
    except sqlite3.DatabaseError:
        pass
    else:
        raise AssertionError("A corrupt source database must not produce a backup")

    assert destination.read_bytes() == sentinel
