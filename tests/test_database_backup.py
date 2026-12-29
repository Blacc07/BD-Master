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



@pytest.mark.parametrize("passphrase", ["bad\nsecret", "bad\rsecret", "bad\r\nsecret", "bad\x00secret"])
def test_encrypted_backup_rejects_multiline_passphrase_before_creating_output(tmp_path, passphrase):
    from bd_master.database.backup import backup_database_encrypted

    source = tmp_path / "live.sqlite3"
    destination = tmp_path / "snapshot.gpg"
    SQLiteRepository(source)

    with pytest.raises(ValueError, match="must not contain newline"):
        backup_database_encrypted(source, destination, passphrase)

    assert not destination.exists()


@pytest.mark.parametrize("passphrase", ["bad\nsecret", "bad\rsecret", "bad\r\nsecret", "bad\x00secret"])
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



def test_db_restore_cli_uses_configured_passphrase_and_restores_to_separate_target(
    tmp_path, monkeypatch, capsys,
):
    import json
    import shutil
    from bd_master import __main__ as cli
    from bd_master.database.backup import backup_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.sqlite3.gpg"
    destination = tmp_path / "restore" / "restored.sqlite3"
    repo = SQLiteRepository(source)
    company = Company("CLI Restore Acceptance Company", "https://cli-restore.example")
    repo.save_company(company, actor="restore-cli-test")
    backup_database_encrypted(source, encrypted, "cli-restore-secret")
    monkeypatch.setenv("BD_MASTER_BACKUP_PASSPHRASE", "cli-restore-secret")

    cli.main(["db-restore", "--backup", str(encrypted), "--destination", str(destination)])

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "DATABASE_RESTORED"
    assert result["integrity"] == "ok"
    restored = SQLiteRepository(destination)
    assert restored.list_companies()[0]["company_id"] == company.company_id


def test_db_restore_cli_wrong_passphrase_does_not_publish_destination(
    tmp_path, monkeypatch,
):
    import shutil
    from bd_master import __main__ as cli
    from bd_master.database.backup import backup_database_encrypted

    if shutil.which("gpg") is None:
        pytest.skip("GPG is not installed")
    source = tmp_path / "source.sqlite3"
    encrypted = tmp_path / "backup.sqlite3.gpg"
    destination = tmp_path / "wrong-key-restore.sqlite3"
    SQLiteRepository(source)
    backup_database_encrypted(source, encrypted, "correct-cli-restore-secret")
    monkeypatch.setenv("BD_MASTER_BACKUP_PASSPHRASE", "incorrect-cli-restore-secret")

    with pytest.raises(RuntimeError, match="could not be decrypted"):
        cli.main(["db-restore", "--backup", str(encrypted), "--destination", str(destination)])

    assert not destination.exists()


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


def test_offsite_upload_requires_gpg_file_and_verifies_remote_metadata(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import os
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "bd-master-20261224.sqlite3.gpg"
    payload = b"encrypted backup bytes"
    backup.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            source_fd = kwargs["pass_fds"][0]
            assert os.lseek(source_fd, 0, os.SEEK_CUR) == 0
            return subprocess.CompletedProcess(args, 0, json.dumps({"VersionId": "version-123", "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii")}), "")
        return subprocess.CompletedProcess(
            args, 0,
            json.dumps({
                "ContentLength": len(payload),
            "VersionId": "version-123",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "Metadata": {"sha256": digest},
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
                "ServerSideEncryption": "AES256",
                "ObjectLockMode": "COMPLIANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }),
            "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    result = upload_encrypted_backup_to_s3(
        backup, "s3://bd-master-backups/prod/backup.gpg",
    )

    assert result["status"] == "OFFSITE_BACKUP_VERIFIED"
    assert result["sha256"] == digest
    assert result["version_id"] == "version-123"
    assert result["server_side_encryption"] == "AES256"
    assert calls[0][1:3] == ["s3api", "get-bucket-versioning"]
    assert calls[1][1:3] == ["s3api", "get-object-lock-configuration"]
    assert calls[2][1:3] == ["s3api", "put-object"]
    assert "--server-side-encryption" in calls[2] and "AES256" in calls[2]
    assert "--checksum-algorithm" in calls[2] and "SHA256" in calls[2]
    assert calls[3][1:3] == ["s3api", "head-object"]
    assert "--checksum-mode" in calls[3] and "ENABLED" in calls[3]
    assert result["checksum_sha256"] == base64.b64encode(bytes.fromhex(digest)).decode("ascii")


def test_offsite_upload_rejects_mismatched_s3_put_checksum_before_head(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import subprocess
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    backup.write_bytes(b"encrypted backup")
    calls = []
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, '{"Status":"Enabled"}', "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            wrong_checksum = base64.b64encode(hashlib.sha256(b"different bytes").digest()).decode("ascii")
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "VersionId": "version-123",
                "ChecksumSHA256": wrong_checksum,
            }), "")
        raise AssertionError("HeadObject must not run after a checksum mismatch")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="upload response checksum does not match"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert [call[1:3] for call in calls] == [
        ["s3api", "get-bucket-versioning"],
        ["s3api", "get-object-lock-configuration"],
        ["s3api", "put-object"],
    ]


def test_offsite_upload_rejects_head_checksum_mismatch_for_pinned_version(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    payload = b"encrypted backup"
    backup = tmp_path / "backup.gpg"
    backup.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    wrong_checksum = base64.b64encode(hashlib.sha256(b"other object bytes").digest()).decode("ascii")
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, '{"Status":"Enabled"}', "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "VersionId": "version-123",
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
            }), "")
        if args[1:3] == ["s3api", "head-object"]:
            assert "--version-id" in args and args[args.index("--version-id") + 1] == "version-123"
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ContentLength": len(payload),
                "VersionId": "version-123",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "Metadata": {"sha256": digest},
                "ChecksumSHA256": wrong_checksum,
                "ServerSideEncryption": "AES256",
                "ObjectLockMode": "COMPLIANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }), "")
        raise AssertionError("Unexpected S3 command")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="verification failed"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert calls[-1][1:3] == ["s3api", "head-object"]
    assert "--checksum-mode" in calls[-1] and "ENABLED" in calls[-1]


def test_offsite_upload_aborts_if_source_changes_during_put_object(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import subprocess
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    original = b"original encrypted backup"
    backup.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    calls = []
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, '{"Status":"Enabled"}', "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            backup.write_bytes(b"changed during upload")
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "VersionId": "version-123",
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
            }), "")
        raise AssertionError("Remote verification must not run after source mutation")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="source changed during upload"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert [call[1:3] for call in calls] == [
        ["s3api", "get-bucket-versioning"],
        ["s3api", "get-object-lock-configuration"],
        ["s3api", "put-object"],
    ]


def test_offsite_upload_supports_explicit_kms_and_rejects_remote_mismatch(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    backup.write_bytes(b"ciphertext")
    digest = hashlib.sha256(b"ciphertext").hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"VersionId": "version-123", "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii")}), "")
        return subprocess.CompletedProcess(
            args, 0,
            json.dumps({
                "ContentLength": 999,
            "VersionId": "version-123",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "Metadata": {"sha256": digest},
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
                "ServerSideEncryption": "aws:kms",
                "ObjectLockMode": "COMPLIANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }),
            "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="verification failed"):
        upload_encrypted_backup_to_s3(
            backup, "s3://bd-master-backups/prod/backup.gpg",
            kms_key_id="arn:aws:kms:eu-west-1:123456789012:key/example",
        )
    assert calls[0][1:3] == ["s3api", "get-bucket-versioning"]
    assert "--ssekms-key-id" in calls[2]


def test_offsite_upload_rejects_plaintext_and_malformed_destinations(tmp_path):
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    plaintext = tmp_path / "database.sqlite3"
    plaintext.write_bytes(b"SQLite")
    with pytest.raises(ValueError, match=".gpg"):
        upload_encrypted_backup_to_s3(plaintext, "s3://bucket/key.gpg")

    encrypted = tmp_path / "backup.gpg"
    encrypted.write_bytes(b"ciphertext")
    for uri in ("https://bucket/key.gpg", "s3://bucket", "s3://bucket/../escape.gpg"):
        with pytest.raises(ValueError, match="s3://bucket/key"):
            upload_encrypted_backup_to_s3(encrypted, uri)


def test_offsite_upload_requires_aws_cli(tmp_path, monkeypatch):
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    backup.write_bytes(b"ciphertext")
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="AWS CLI"):
        upload_encrypted_backup_to_s3(backup, "s3://bucket/path/backup.gpg")


def test_offsite_download_verifies_digest_and_publishes_encrypted_file(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"verified ciphertext"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "head-object"]:
            return subprocess.CompletedProcess(
                args, 0,
                json.dumps({
                    "ContentLength": len(payload),
                    "VersionId": "version-123",
                    "LastModified": datetime.now(timezone.utc).isoformat(),
                    "ObjectLockMode": "COMPLIANCE",
                    "ObjectLockRetainUntilDate": (datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                    "Metadata": {"sha256": digest},
                    "ServerSideEncryption": "aws:kms",
                }),
                "",
            )
        Path(args[-1]).write_bytes(payload)
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"VersionId": "version-123"}), "",
        )

    from pathlib import Path
    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    destination = tmp_path / "recovered.gpg"
    result = download_verified_backup_from_s3(
        "s3://private-bucket/backups/snapshot.gpg", destination,
    )

    assert result["status"] == "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED"
    assert result["sha256"] == digest
    assert result["version_id"] == "version-123"
    assert destination.read_bytes() == payload
    assert destination.stat().st_mode & 0o777 == 0o600
    assert calls[0][1:3] == ["s3api", "head-object"]
    assert calls[1][1:3] == ["s3api", "get-object"]
    assert "--version-id" in calls[1] and "version-123" in calls[1]


def test_offsite_download_rejects_digest_mismatch_and_keeps_existing_target(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"tampered ciphertext"
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        if args[1:3] == ["s3api", "head-object"]:
            return subprocess.CompletedProcess(
                args, 0,
                json.dumps({
                    "ContentLength": len(payload),
                    "VersionId": "version-123",
                    "LastModified": datetime.now(timezone.utc).isoformat(),
                    "ObjectLockMode": "COMPLIANCE",
                    "ObjectLockRetainUntilDate": (datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                    "Metadata": {"sha256": hashlib.sha256(b"different").hexdigest()},
                    "ServerSideEncryption": "AES256",
                }),
                "",
            )
        Path(args[-1]).write_bytes(payload)
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"VersionId": "version-123"}), "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    destination = tmp_path / "existing.gpg"
    destination.write_bytes(b"preserve me")
    with pytest.raises(FileExistsError):
        download_verified_backup_from_s3(
            "s3://private-bucket/backups/snapshot.gpg", destination,
        )
    assert destination.read_bytes() == b"preserve me"

    destination.unlink()
    with pytest.raises(RuntimeError, match="SHA-256 verification"):
        download_verified_backup_from_s3(
            "s3://private-bucket/backups/snapshot.gpg", destination,
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.download"))


def test_offsite_download_rejects_non_encrypted_destination_and_invalid_uri(tmp_path):
    from bd_master.database.offsite import download_verified_backup_from_s3

    with pytest.raises(ValueError, match=".gpg"):
        download_verified_backup_from_s3(
            "s3://private-bucket/backups/snapshot.gpg", tmp_path / "snapshot.sqlite3",
        )
    with pytest.raises(ValueError, match="s3://bucket/key"):
        download_verified_backup_from_s3(
            "https://example.com/backup.gpg", tmp_path / "snapshot.gpg",
        )


def test_offsite_download_rejects_symlink_destination(tmp_path, monkeypatch):
    from bd_master.database.offsite import download_verified_backup_from_s3

    target = tmp_path / "important.gpg"
    target.write_bytes(b"preserve target")
    link = tmp_path / "recovered.gpg"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link"):
        download_verified_backup_from_s3(
            "s3://private-bucket/backups/snapshot.gpg", link,
        )
    assert target.read_bytes() == b"preserve target"
    assert link.is_symlink()


def test_offsite_download_no_overwrite_publication_uses_atomic_link(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"verified backup"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        if args[1:3] == ["s3api", "head-object"]:
            return subprocess.CompletedProcess(
                args, 0,
                json.dumps({
                    "ContentLength": len(payload),
                    "VersionId": "version-123",
                    "LastModified": datetime.now(timezone.utc).isoformat(),
                    "ObjectLockMode": "COMPLIANCE",
                    "ObjectLockRetainUntilDate": (datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                    "Metadata": {"sha256": digest},
                    "ServerSideEncryption": "AES256",
                }),
                "",
            )
        Path(args[-1]).write_bytes(payload)
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"VersionId": "version-123"}), "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    destination = tmp_path / "new.gpg"
    result = download_verified_backup_from_s3(
        "s3://private-bucket/backups/snapshot.gpg", destination,
    )
    assert result["status"] == "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED"
    assert destination.read_bytes() == payload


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


def test_offsite_download_rejects_symlinked_parent_directory(tmp_path, monkeypatch):
    from bd_master.database.offsite import download_verified_backup_from_s3

    real_parent = tmp_path / "real"
    real_parent.mkdir()
    linked_parent = tmp_path / "linked"
    try:
        linked_parent.symlink_to(real_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(OSError):
        download_verified_backup_from_s3(
            "s3://private-bucket/backups/snapshot.gpg",
            linked_parent / "restored.gpg",
        )
    assert not (real_parent / "restored.gpg").exists()


def test_offsite_download_fsyncs_verified_artifact_and_destination_directory(tmp_path, monkeypatch):
    import hashlib
    import json
    import os
    import subprocess
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"durably published backup"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        if args[1:3] == ["s3api", "head-object"]:
            return subprocess.CompletedProcess(
                args, 0,
                json.dumps({
                    "ContentLength": len(payload),
                    "VersionId": "version-123",
                    "LastModified": datetime.now(timezone.utc).isoformat(),
                    "ObjectLockMode": "COMPLIANCE",
                    "ObjectLockRetainUntilDate": (datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                    "Metadata": {"sha256": digest},
                    "ServerSideEncryption": "AES256",
                }),
                "",
            )
        Path(args[-1]).write_bytes(payload)
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"VersionId": "version-123"}), "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    calls = []
    real_fsync = os.fsync

    def tracking_fsync(fd):
        calls.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr("bd_master.database.backup.os.fsync", tracking_fsync)
    result = download_verified_backup_from_s3(
        "s3://private-bucket/backups/snapshot.gpg", tmp_path / "restored.gpg",
    )
    assert result["status"] == "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED"
    assert len(calls) >= 2


def test_offsite_upload_rejects_symlinked_parent_directory(tmp_path):
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    real_parent = tmp_path / "real"
    real_parent.mkdir()
    backup = real_parent / "backup.gpg"
    backup.write_bytes(b"encrypted backup")
    linked_parent = tmp_path / "linked"
    try:
        linked_parent.symlink_to(real_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    with pytest.raises(OSError):
        upload_encrypted_backup_to_s3(
            linked_parent / "backup.gpg", "s3://private-bucket/backups/backup.gpg",
        )


def test_s3_bucket_protection_requires_versioning_and_compliance_retention(monkeypatch):
    import json
    import subprocess
    from bd_master.database.offsite import verify_s3_backup_bucket_protection

    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[2] == "get-bucket-versioning":
            payload = {"Status": "Enabled"}
        else:
            payload = {
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                }
            }
        return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    result = verify_s3_backup_bucket_protection("private-backups")
    assert result["status"] == "OFFSITE_BUCKET_PROTECTION_VERIFIED"
    assert result["configured_retention_days"] == 45
    assert len(calls) == 2


@pytest.mark.parametrize(
    "versioning,lock,error",
    [
        ({"Status": "Suspended"}, {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}}}}, "versioning"),
        ({"Status": "Enabled"}, {"ObjectLockConfiguration": {"ObjectLockEnabled": "Disabled"}}, "Object Lock"),
        ({"Status": "Enabled"}, {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 45}}}}, "COMPLIANCE"),
        ({"Status": "Enabled"}, {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 7}}}}, "shorter"),
        (["Enabled"], {}, "invalid bucket-versioning"),
        ({"Status": "Enabled"}, {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Years": True}}}}, "retention period is invalid"),
    ],
)
def test_s3_bucket_protection_fails_closed_on_weak_configuration(
    monkeypatch, versioning, lock, error,
):
    import json
    import subprocess
    from bd_master.database.offsite import verify_s3_backup_bucket_protection

    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        payload = versioning if args[2] == "get-bucket-versioning" else lock
        return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match=error):
        verify_s3_backup_bucket_protection("private-backups")


def test_cli_exposes_read_only_s3_backup_protection_check(monkeypatch, capsys):
    import json
    from bd_master import __main__ as cli

    calls = []
    monkeypatch.setattr(
        cli, "verify_s3_backup_bucket_protection",
        lambda bucket, minimum_retention_days=30: calls.append(
            (bucket, minimum_retention_days)
        ) or {"status": "OFFSITE_BUCKET_PROTECTION_VERIFIED"},
    )
    cli.main([
        "db-backup-protection-check", "--bucket", "private-backups",
        "--minimum-retention-days", "45",
    ])

    assert calls == [("private-backups", 45)]
    assert json.loads(capsys.readouterr().out)["status"] == "OFFSITE_BUCKET_PROTECTION_VERIFIED"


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


@pytest.mark.parametrize(
    "lock_mode,retention_days",
    [("GOVERNANCE", 45), ("COMPLIANCE", 5), (None, 45)],
)
def test_offsite_upload_rejects_missing_or_weak_object_lock(
    tmp_path, monkeypatch, lock_mode, retention_days,
):
    import base64
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    payload = b"encrypted backup"
    backup.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"VersionId": "version-123", "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii")}), "")
        metadata = {
            "ContentLength": len(payload),
            "VersionId": "version-123",
                "LastModified": datetime.now(timezone.utc).isoformat(),
            "Metadata": {"sha256": digest},
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
            "ServerSideEncryption": "AES256",
            "ObjectLockRetainUntilDate": (
                datetime.now(timezone.utc) + timedelta(days=retention_days)
            ).isoformat(),
        }
        if lock_mode is not None:
            metadata["ObjectLockMode"] = lock_mode
        return subprocess.CompletedProcess(args, 0, json.dumps(metadata), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="COMPLIANCE retention"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )


def test_cli_passes_minimum_object_retention_to_s3_upload(monkeypatch, capsys):
    import json
    from bd_master import __main__ as cli

    calls = []
    monkeypatch.setattr(
        cli, "upload_encrypted_backup_to_s3",
        lambda backup, destination, kms_key_id=None, minimum_retention_days=30: calls.append(
            (backup, destination, kms_key_id, minimum_retention_days)
        ) or {"status": "OFFSITE_BACKUP_VERIFIED"},
    )
    cli.main([
        "db-backup-upload", "--backup", "backup.gpg",
        "--destination", "s3://private-backups/prod/backup.gpg",
        "--minimum-retention-days", "60",
    ])

    assert calls == [(
        "backup.gpg", "s3://private-backups/prod/backup.gpg", None, 60,
    )]
    assert json.loads(capsys.readouterr().out)["status"] == "OFFSITE_BACKUP_VERIFIED"


def test_s3_backup_retention_policy_cannot_be_lowered_below_30_days(tmp_path):
    from bd_master.database.offsite import (
        download_verified_backup_from_s3,
        upload_encrypted_backup_to_s3,
        verify_s3_backup_bucket_protection,
    )

    backup = tmp_path / "backup.gpg"
    backup.write_bytes(b"ciphertext")
    with pytest.raises(ValueError, match="at least 30"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
            minimum_retention_days=29,
        )
    with pytest.raises(ValueError, match="at least 30"):
        verify_s3_backup_bucket_protection(
            "private-backups", minimum_retention_days=29,
        )
    with pytest.raises(ValueError, match="at least 30"):
        download_verified_backup_from_s3(
            "s3://private-backups/prod/backup.gpg", tmp_path / "backup.gpg",
            minimum_retention_days=29,
        )


def test_offsite_upload_refuses_unprotected_bucket_before_transfer(tmp_path, monkeypatch):
    import json
    import subprocess
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    backup.write_bytes(b"encrypted backup")
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, '{"Status":"Suspended"}', "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        raise AssertionError("Upload must not begin when bucket protection preflight fails")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="versioning is not enabled"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert len(calls) == 1
    assert calls[0][1:3] == ["s3api", "get-bucket-versioning"]


def test_offsite_download_rejects_unprotected_object_before_download(tmp_path, monkeypatch):
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import download_verified_backup_from_s3

    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(
            args, 0,
            json.dumps({
                "ContentLength": 12,
                    "VersionId": "version-123",
                "Metadata": {"sha256": "a" * 64},
                "ServerSideEncryption": "AES256",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "ObjectLockMode": "GOVERNANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }),
            "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="COMPLIANCE retention"):
        download_verified_backup_from_s3(
            "s3://private-backups/prod/backup.gpg", tmp_path / "backup.gpg",
        )
    assert len(calls) == 1
    assert calls[0][1:3] == ["s3api", "head-object"]
    assert not (tmp_path / "backup.gpg").exists()


def test_cli_passes_minimum_retention_to_s3_download(monkeypatch, capsys):
    import json
    from bd_master import __main__ as cli

    calls = []
    monkeypatch.setattr(
        cli, "download_verified_backup_from_s3",
        lambda source, destination, overwrite=False, minimum_retention_days=30: calls.append(
            (source, destination, overwrite, minimum_retention_days)
        ) or {"status": "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED"},
    )
    cli.main([
        "db-backup-download", "--source", "s3://private-backups/prod/backup.gpg",
        "--destination", "backup.gpg", "--minimum-retention-days", "60",
    ])

    assert calls == [(
        "s3://private-backups/prod/backup.gpg", "backup.gpg", False, 60,
    )]
    assert json.loads(capsys.readouterr().out)["status"] == "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED"


def test_offsite_download_rejects_null_s3_version_id_before_download(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"ciphertext"
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(
            args, 0,
            json.dumps({
                "VersionId": "null",
                "ContentLength": len(payload),
                "Metadata": {"sha256": hashlib.sha256(payload).hexdigest()},
                "ServerSideEncryption": "AES256",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "ObjectLockMode": "COMPLIANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }),
            "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="valid version ID"):
        download_verified_backup_from_s3(
            "s3://private-backups/prod/backup.gpg", tmp_path / "backup.gpg",
        )
    assert len(calls) == 1
    assert calls[0][1:3] == ["s3api", "head-object"]
    assert not (tmp_path / "backup.gpg").exists()


def test_offsite_upload_rejects_unversioned_s3_object(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "backup.gpg"
    payload = b"encrypted backup"
    backup.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"VersionId": "version-123", "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii")}), "")
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "VersionId": "null",
            "ContentLength": len(payload),
            "LastModified": datetime.now(timezone.utc).isoformat(),
            "Metadata": {"sha256": digest},
                "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
            "ServerSideEncryption": "AES256",
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": (
                datetime.now(timezone.utc) + timedelta(days=45)
            ).isoformat(),
        }), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="Remote backup verification failed"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )


def test_offsite_download_rejects_version_change_between_head_and_get(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from bd_master.database.offsite import download_verified_backup_from_s3

    payload = b"versioned ciphertext"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "head-object"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "VersionId": "version-123",
                "ContentLength": len(payload),
                "Metadata": {"sha256": digest},
                "ServerSideEncryption": "AES256",
                "LastModified": datetime.now(timezone.utc).isoformat(),
                "ObjectLockMode": "COMPLIANCE",
                "ObjectLockRetainUntilDate": (
                    datetime.now(timezone.utc) + timedelta(days=45)
                ).isoformat(),
            }), "")
        Path(args[-1]).write_bytes(payload)
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"VersionId": "version-456"}), "",
        )

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    destination = tmp_path / "backup.gpg"
    with pytest.raises(RuntimeError, match="different object version"):
        download_verified_backup_from_s3(
            "s3://private-backups/prod/backup.gpg", destination,
        )
    assert calls[1][1:3] == ["s3api", "get-object"]
    assert "--version-id" in calls[1] and "version-123" in calls[1]
    assert not destination.exists()



def test_offsite_upload_heads_the_exact_version_returned_by_put_object(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from datetime import datetime, timedelta, timezone
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    payload = b"version-pinned backup"
    digest = hashlib.sha256(payload).hexdigest()
    backup = tmp_path / "version-pinned.gpg"
    backup.write_bytes(payload)
    calls = []
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        if args[1:3] == ["s3api", "put-object"]:
            import base64
            return subprocess.CompletedProcess(
                args, 0, json.dumps({
                    "VersionId": "upload-version",
                    "ChecksumSHA256": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
                }), "",
            )
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "VersionId": "head-version",
            "ContentLength": len(payload),
            "LastModified": datetime.now(timezone.utc).isoformat(),
            "Metadata": {"sha256": digest},
            "ServerSideEncryption": "AES256",
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": (
                datetime.now(timezone.utc) + timedelta(days=45)
            ).isoformat(),
        }), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="Remote backup verification failed"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )

    assert calls[2][1:3] == ["s3api", "put-object"]
    assert calls[3][1:3] == ["s3api", "head-object"]
    assert "--version-id" in calls[3]
    assert calls[3][calls[3].index("--version-id") + 1] == "upload-version"


def test_offsite_upload_rejects_missing_put_object_version_id(tmp_path, monkeypatch):
    import json
    import subprocess
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "missing-version.gpg"
    backup.write_bytes(b"encrypted")
    calls = []
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        import base64
        import hashlib
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "ChecksumSHA256": base64.b64encode(
                hashlib.sha256(b"encrypted").digest()
            ).decode("ascii"),
        }), "")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="concrete object VersionId"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert calls[-1][1:3] == ["s3api", "put-object"]


def test_offsite_upload_rejects_files_above_single_put_object_limit(tmp_path, monkeypatch):
    from bd_master.database.offsite import (
        MAX_S3_PUT_OBJECT_BYTES, upload_encrypted_backup_to_s3,
    )

    monkeypatch.setattr(
        "bd_master.database.offsite.shutil.which",
        lambda _: pytest.fail("oversized backup must fail before checking AWS CLI"),
    )
    monkeypatch.setattr(
        "bd_master.database.offsite.subprocess.run",
        lambda *args, **kwargs: pytest.fail("oversized backup must fail before S3 requests"),
    )
    backup = tmp_path / "large.gpg"
    with backup.open("wb") as handle:
        handle.truncate(MAX_S3_PUT_OBJECT_BYTES + 1)

    with pytest.raises(ValueError, match="5 GB single-request"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )



def test_offsite_upload_rejects_source_mutation_during_hashing(tmp_path, monkeypatch):
    import hashlib
    import json
    import subprocess
    from bd_master.database.offsite import upload_encrypted_backup_to_s3

    backup = tmp_path / "mutating.gpg"
    backup.write_bytes(b"original encrypted backup")
    calls = []
    monkeypatch.setattr("bd_master.database.offsite.shutil.which", lambda _: "/usr/bin/aws")
    original_digest = hashlib.file_digest

    def mutate_after_digest(fileobj, algorithm):
        digest = original_digest(fileobj, algorithm)
        with backup.open("ab") as handle:
            handle.write(b"concurrent mutation")
        return digest

    monkeypatch.setattr("bd_master.database.offsite.hashlib.file_digest", mutate_after_digest)

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["s3api", "get-bucket-versioning"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({"Status": "Enabled"}), "")
        if args[1:3] == ["s3api", "get-object-lock-configuration"]:
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "ObjectLockConfiguration": {
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 45}},
                },
            }), "")
        pytest.fail("mutated source must be rejected before PutObject")

    monkeypatch.setattr("bd_master.database.offsite.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="changed during hashing"):
        upload_encrypted_backup_to_s3(
            backup, "s3://private-backups/prod/backup.gpg",
        )
    assert all(call[1:3] != ["s3api", "put-object"] for call in calls)
