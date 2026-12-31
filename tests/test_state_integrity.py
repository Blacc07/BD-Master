import sqlite3

import pytest

from bd_master.database.integrity import verify_sqlite_state


def test_sqlite_state_integrity_passes_for_valid_database(tmp_path):
    database = tmp_path / "state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE companies (company_id TEXT PRIMARY KEY)")
    connection.execute("CREATE TABLE evidence (evidence_id TEXT PRIMARY KEY)")
    connection.commit()
    connection.close()

    result = verify_sqlite_state(database)

    assert result["status"] == "PASS"
    assert result["integrity_check"] == ["ok"]
    assert result["foreign_key_violations"] == []
    assert result["missing_required_tables"] == []
    assert result["read_only"] is True


def test_sqlite_state_integrity_reports_foreign_key_violations(tmp_path):
    database = tmp_path / "state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys=OFF")
    connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
    connection.execute(
        "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
    )
    connection.execute("INSERT INTO child(parent_id) VALUES (404)")
    connection.commit()
    connection.close()

    result = verify_sqlite_state(database)

    assert result["status"] == "FAIL"
    assert len(result["foreign_key_violations"]) == 1
    assert result["foreign_key_violations"][0]["table"] == "child"


def test_sqlite_state_integrity_reports_corrupt_database(tmp_path):
    database = tmp_path / "corrupt.sqlite3"
    database.write_bytes(b"not a sqlite database")

    result = verify_sqlite_state(database)

    assert result["status"] == "FAIL"
    assert result["error"]
    assert result["read_only"] is True


def test_sqlite_state_integrity_rejects_missing_and_symlink_paths(tmp_path):
    with pytest.raises(FileNotFoundError):
        verify_sqlite_state(tmp_path / "missing.sqlite3")

    target = tmp_path / "target.sqlite3"
    sqlite3.connect(target).close()
    link = tmp_path / "linked.sqlite3"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link"):
        verify_sqlite_state(link)

    directory_link = tmp_path / "directory-link"
    try:
        directory_link.symlink_to(tmp_path, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link"):
        verify_sqlite_state(directory_link / "target.sqlite3")


def test_sqlite_state_integrity_reports_database_open_errors(tmp_path, monkeypatch):
    database = tmp_path / "state.sqlite3"
    database.write_bytes(b"placeholder")

    def fail_to_open(*args, **kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(sqlite3, "connect", fail_to_open)

    result = verify_sqlite_state(database)

    assert result["status"] == "FAIL"
    assert "unable to open database file" in result["error"]
    assert result["read_only"] is True



def test_sqlite_state_integrity_rejects_valid_but_unrelated_database(tmp_path):
    database = tmp_path / "unrelated.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE unrelated (value TEXT)")
    connection.commit()
    connection.close()

    result = verify_sqlite_state(database)

    assert result["status"] == "FAIL"
    assert result["missing_required_tables"] == ["supported BD Master schema"]

def test_sqlite_state_integrity_does_not_reopen_resolved_path(tmp_path, monkeypatch):
    database = tmp_path / "state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE companies (company_id TEXT PRIMARY KEY)")
    connection.execute("CREATE TABLE evidence (evidence_id TEXT PRIMARY KEY)")
    connection.commit()
    connection.close()

    def forbidden_resolve(*args, **kwargs):
        raise AssertionError("verification must use the anchored no-follow file descriptor")

    monkeypatch.setattr("pathlib.Path.resolve", forbidden_resolve)
    result = verify_sqlite_state(database)

    assert result["status"] == "PASS"
    assert result["read_only"] is True




def test_token_project_discovery_schema_passes_without_legacy_identity_tables(tmp_path):
    database = tmp_path / "token-state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("""
        CREATE TABLE token_discovery_candidates (
            token_candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chain_id TEXT NOT NULL,
            token_address TEXT NOT NULL,
            signals_json TEXT NOT NULL,
            source_urls_json TEXT NOT NULL,
            market_observations_json TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'UNREVIEWED',
            qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
            UNIQUE(chain_id, token_address)
        )
    """)
    connection.commit()
    connection.close()

    result = verify_sqlite_state(database)

    assert result["status"] == "PASS"
    assert result["schema_profile"] == "token_project_discovery"
    assert result["missing_required_tables"] == []
    assert result["integrity_check"] == ["ok"]
    assert result["foreign_key_violations"] == []
    assert result["read_only"] is True


def test_token_project_schema_with_wrong_columns_does_not_pass(tmp_path):
    database = tmp_path / "wrong-token-state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE token_discovery_candidates (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()

    result = verify_sqlite_state(database)

    assert result["status"] == "FAIL"
    assert result["schema_profile"] == "unknown"
