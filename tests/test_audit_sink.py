import base64
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

APP_ACCOUNT = "111111111111"
AUDIT_ACCOUNT = "222222222222"
KMS_KEY = "arn:aws:kms:us-east-1:222222222222:key/12345678-1234-1234-1234-123456789012"

from bd_master.database import audit_sink
from bd_master.database.repository import SQLiteRepository


def event_record():
    payload = {"decision": "APPROVE", "review_id": 42}
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {
        "outbox_event_id": str(uuid.uuid4()),
        "event_type": "review.decision",
        "actor_issuer": "https://issuer.example/tenant/v2.0",
        "actor_subject": "stable-subject",
        "entity_type": "company",
        "entity_id": "company-42",
        "payload_json": payload_json,
        "payload_sha256": hashlib.sha256(payload_json.encode()).hexdigest(),
        "occurred_at": "2026-12-26T10:00:00+00:00",
    }


def remote_metadata(event, kms_key=KMS_KEY):
    envelope, payload_digest = audit_sink._canonical_payload(event)
    body = json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode()
    body_digest = hashlib.sha256(body).hexdigest()
    checksum = base64.b64encode(hashlib.sha256(body).digest()).decode()
    now = datetime.now(timezone.utc)
    return {
        "VersionId": "version-001",
        "LastModified": now.isoformat(),
        "ObjectLockMode": "COMPLIANCE",
        "ObjectLockRetainUntilDate": (now + timedelta(days=366)).isoformat(),
        "ContentLength": len(body),
        "ChecksumSHA256": checksum,
        "Metadata": {"sha256": body_digest, "payload-sha256": payload_digest},
        "ServerSideEncryption": "aws:kms",
        "SSEKMSKeyId": kms_key,
    }


def test_canonical_payload_rejects_tampered_immutable_digest():
    event = event_record()
    event["payload_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="digest"):
        audit_sink._canonical_payload(event)


def test_s3_audit_sink_writes_and_verifies_versioned_compliance_object(tmp_path, monkeypatch):
    event = event_record()
    remote = remote_metadata(event)
    calls = []

    monkeypatch.setattr(audit_sink.shutil, "which", lambda name: "/usr/bin/aws")

    def fake_run(args, **kwargs):
        calls.append(args)
        if "sts" in args:
            return SimpleNamespace(stdout=APP_ACCOUNT + "\n")
        if "put-object" in args:
            body_path = args[args.index("--body") + 1]
            assert open(body_path, "rb").read()
            assert args[args.index("--object-lock-mode") + 1] == "COMPLIANCE"
            assert args[args.index("--if-none-match") + 1] == "*"
            return SimpleNamespace(stdout=json.dumps({"VersionId": "version-001"}))
        assert "--version-id" in args
        return SimpleNamespace(stdout=json.dumps(remote))

    monkeypatch.setattr(audit_sink.subprocess, "run", fake_run)
    result = audit_sink.upload_audit_event_to_s3(
        event, "s3://bd-master-audit-archive/prod",
        kms_key_id=KMS_KEY, application_account_id=APP_ACCOUNT,
        expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
    )

    assert result["status"] == "AUDIT_EVENT_REMOTE_VERIFIED"
    assert result["version_id"] == "version-001"
    assert result["object_lock_mode"] == "COMPLIANCE"
    assert len(calls) == 3


def test_s3_audit_sink_rejects_remote_integrity_or_retention_mismatch(monkeypatch):
    event = event_record()
    remote = remote_metadata(event)
    remote["Metadata"]["sha256"] = "0" * 64
    monkeypatch.setattr(audit_sink.shutil, "which", lambda name: "/usr/bin/aws")
    monkeypatch.setattr(
        audit_sink.subprocess, "run",
        lambda args, **kwargs: SimpleNamespace(
            stdout=APP_ACCOUNT + "\n" if "sts" in args else (
                json.dumps({"VersionId": "version-001"})
                if "put-object" in args else json.dumps(remote)
            )
        ),
    )

    with pytest.raises(RuntimeError, match="integrity"):
        audit_sink.upload_audit_event_to_s3(
            event, "s3://bd-master-audit-archive/prod",
            kms_key_id=KMS_KEY, application_account_id=APP_ACCOUNT,
        expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
        )


def test_s3_audit_sink_rejects_missing_configuration_and_invalid_destination():
    event = event_record()
    with pytest.raises(ValueError, match="KMS key"):
        audit_sink.upload_audit_event_to_s3(
            event, "s3://bucket/audit", kms_key_id="", application_account_id=APP_ACCOUNT,
            expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
        )
    with pytest.raises(ValueError, match="destination"):
        audit_sink.upload_audit_event_to_s3(
            event, "s3://bucket/../escape", kms_key_id=KMS_KEY,
            application_account_id=APP_ACCOUNT,
            expected_bucket_owner_account_id=AUDIT_ACCOUNT,
            minimum_retention_days=365,
        )


def seed_outbox(repo, event):
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        repo._insert_audit_outbox_event(
            connection,
            event_id=event["outbox_event_id"],
            event_type=event["event_type"],
            actor_issuer=event["actor_issuer"],
            actor_subject=event["actor_subject"],
            entity_type=event["entity_type"],
            entity_id=event["entity_id"],
            payload=json.loads(event["payload_json"]),
            occurred_at=now,
        )


def test_audit_worker_acknowledges_only_after_sink_verification(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "audit-worker.sqlite3")
    event = event_record()
    seed_outbox(repo, event)
    monkeypatch.setattr(
        audit_sink, "upload_audit_event_to_s3",
        lambda *args, **kwargs: {"version_id": "remote-version-42"},
    )

    result = audit_sink.deliver_audit_outbox_batch(
        repo, "s3://audit-archive/prod", worker_id="audit-worker-1",
        kms_key_id=KMS_KEY, application_account_id=APP_ACCOUNT,
        expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
    )

    assert result["acknowledged"] == 1
    assert result["status"] == "PASS"
    with repo._connect() as connection:
        delivery = connection.execute("SELECT * FROM audit_outbox_delivery").fetchone()
    assert delivery["state"] == "ACKNOWLEDGED"
    assert delivery["sink_receipt"] == "remote-version-42"


def test_audit_worker_retries_without_leaking_sink_error_text(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "audit-worker-retry.sqlite3")
    event = event_record()
    seed_outbox(repo, event)

    def fail(*args, **kwargs):
        raise RuntimeError("secret endpoint credential must not be stored")

    monkeypatch.setattr(audit_sink, "upload_audit_event_to_s3", fail)
    result = audit_sink.deliver_audit_outbox_batch(
        repo, "s3://audit-archive/prod", worker_id="audit-worker-1",
        kms_key_id=KMS_KEY, application_account_id=APP_ACCOUNT,
        expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
    )

    assert result["retry_scheduled"] == 1
    with repo._connect() as connection:
        delivery = connection.execute("SELECT * FROM audit_outbox_delivery").fetchone()
    assert delivery["state"] == "RETRY"
    assert delivery["last_error_code"] == "AUDIT_SINK_FAILURE"
    assert "secret" not in str(dict(delivery))


def test_audit_worker_dead_letters_after_bounded_attempts(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "audit-worker-dead-letter.sqlite3")
    event = event_record()
    seed_outbox(repo, event)
    monkeypatch.setattr(
        audit_sink, "upload_audit_event_to_s3",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("sink down")),
    )

    result = audit_sink.deliver_audit_outbox_batch(
        repo, "s3://audit-archive/prod", worker_id="audit-worker-1",
        kms_key_id=KMS_KEY, application_account_id=APP_ACCOUNT,
        expected_bucket_owner_account_id=AUDIT_ACCOUNT, minimum_retention_days=365,
        max_attempts=1,
    )

    assert result["dead_lettered"] == 1
    with repo._connect() as connection:
        delivery = connection.execute("SELECT * FROM audit_outbox_delivery").fetchone()
    assert delivery["state"] == "DEAD_LETTER"

def test_audit_sink_requires_distinct_accounts_and_audit_account_kms_key():
    event = event_record()
    with pytest.raises(ValueError, match="separate AWS account"):
        audit_sink.upload_audit_event_to_s3(
            event, "s3://audit-bucket/prod",
            kms_key_id=KMS_KEY,
            application_account_id=AUDIT_ACCOUNT,
            expected_bucket_owner_account_id=AUDIT_ACCOUNT,
            minimum_retention_days=365,
        )
    with pytest.raises(ValueError, match="independent audit account"):
        audit_sink.upload_audit_event_to_s3(
            event, "s3://audit-bucket/prod",
            kms_key_id="arn:aws:kms:us-east-1:111111111111:key/12345678-1234-1234-1234-123456789012",
            application_account_id=APP_ACCOUNT,
            expected_bucket_owner_account_id=AUDIT_ACCOUNT,
            minimum_retention_days=365,
        )


def test_canonical_payload_rejects_unbounded_or_controlled_metadata():
    event = event_record()
    event["actor_subject"] = "bad\nsubject"
    with pytest.raises(ValueError, match="actor_subject"):
        audit_sink._canonical_payload(event)

def test_audit_delivery_cli_requires_explicit_cross_account_configuration():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "audit-outbox-deliver",
        "--db", "state.sqlite3",
        "--destination", "s3://audit-archive/prod",
        "--kms-key-arn", KMS_KEY,
        "--application-account-id", APP_ACCOUNT,
        "--audit-bucket-owner-account-id", AUDIT_ACCOUNT,
        "--minimum-retention-days", "365",
        "--worker-id", "test-audit-worker",
    ])
    assert args.command == "audit-outbox-deliver"
    assert args.minimum_retention_days == 365
    assert args.application_account_id != args.audit_bucket_owner_account_id

def test_claimed_audit_attempt_count_includes_current_lease(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-attempt-count.sqlite3")
    event = event_record()
    seed_outbox(repo, event)
    now = datetime.now(timezone.utc)
    claimed = repo.claim_audit_outbox_batch(
        worker_id="audit-worker-1",
        now=now.isoformat(),
        lease_expires_at=(now + timedelta(minutes=2)).isoformat(),
    )
    assert len(claimed) == 1
    assert claimed[0]["delivery_attempt_count"] == 1
    with repo._connect() as connection:
        row = connection.execute(
            "SELECT attempt_count FROM audit_outbox_delivery WHERE outbox_event_id=?",
            (event["outbox_event_id"],),
        ).fetchone()
    assert row["attempt_count"] == 1

