"""Independent S3 Object Lock COMPLIANCE sink for immutable audit events."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit


_EVENT_ID = re.compile(r"^[A-Za-z0-9-]{16,64}$")


def _parse_s3_destination(destination_uri: str) -> tuple[str, str]:
    parsed = urlsplit(destination_uri)
    if (
        parsed.scheme != "s3" or not parsed.netloc or parsed.username
        or parsed.password or parsed.query or parsed.fragment
        or any(part in {".", ".."} for part in parsed.path.split("/"))
    ):
        raise ValueError("Audit destination must be an exact s3://bucket/optional-prefix URI")
    return parsed.netloc, parsed.path.strip("/")


def _canonical_payload(event: dict) -> tuple[dict, str]:
    required = (
        "outbox_event_id", "event_type", "actor_issuer", "actor_subject",
        "entity_type", "entity_id", "payload_json", "payload_sha256", "occurred_at",
    )
    if not isinstance(event, dict) or any(key not in event for key in required):
        raise ValueError("Audit outbox event is incomplete")
    event_id = event["outbox_event_id"]
    if not isinstance(event_id, str) or not _EVENT_ID.fullmatch(event_id):
        raise ValueError("Audit event ID is not a safe object-key component")
    limits = {
        "event_type": 128, "actor_issuer": 512, "actor_subject": 512,
        "entity_type": 64, "entity_id": 256, "occurred_at": 64,
    }
    for field, maximum in limits.items():
        value = event[field]
        if (not isinstance(value, str) or not value.strip()
                or len(value) > maximum or any(ord(char) < 32 for char in value)):
            raise ValueError(f"Audit event field {field} is invalid or exceeds its limit")
    payload_text = event["payload_json"]
    if not isinstance(payload_text, str) or len(payload_text.encode("utf-8")) > 65536:
        raise ValueError("Audit event payload must be bounded JSON text")
    payload_hash = event["payload_sha256"]
    if (not isinstance(payload_hash, str) or len(payload_hash) != 64
            or any(char not in "0123456789abcdef" for char in payload_hash)):
        raise ValueError("Audit event payload digest must be lowercase SHA-256 hex")
    try:
        payload = json.loads(payload_text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Audit event payload is invalid JSON") from exc
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if canonical != payload_text or digest != event["payload_sha256"]:
        raise ValueError("Audit event payload digest does not match its immutable record")
    envelope = {
        "schema_version": 1,
        "event_id": event_id,
        "event_type": event["event_type"],
        "actor": {"issuer": event["actor_issuer"], "subject": event["actor_subject"]},
        "entity": {"type": event["entity_type"], "id": event["entity_id"]},
        "occurred_at": event["occurred_at"],
        "payload": payload,
        "payload_sha256": digest,
    }
    return envelope, digest


def upload_audit_event_to_s3(
    event: dict,
    destination_uri: str,
    *,
    kms_key_id: str,
    application_account_id: str,
    expected_bucket_owner_account_id: str,
    minimum_retention_days: int,
    timeout_seconds: int = 60,
) -> dict:
    """Write one audit event under S3 Object Lock COMPLIANCE and verify its version.

    The destination must be a dedicated, versioned Object Lock bucket in an
    independently administered account. AWS credentials are obtained only
    from the AWS CLI's workload identity chain; no static credentials accepted.
    """
    key_match = re.fullmatch(r"arn:[a-z0-9-]+:kms:[a-z0-9-]+:(\d{12}):key/[0-9a-fA-F-]{36}", kms_key_id) if isinstance(kms_key_id, str) else None
    if not key_match:
        raise ValueError("A dedicated audit KMS key ARN is required")
    for label, account in (("application", application_account_id), ("audit bucket owner", expected_bucket_owner_account_id)):
        if not isinstance(account, str) or not re.fullmatch(r"\d{12}", account):
            raise ValueError(f"A valid {label} AWS account ID is required")
    if application_account_id == expected_bucket_owner_account_id:
        raise ValueError("Audit bucket must be owned by a separate AWS account")
    if key_match.group(1) != expected_bucket_owner_account_id:
        raise ValueError("Audit KMS key must be owned by the independent audit account")
    if (not isinstance(minimum_retention_days, int)
            or isinstance(minimum_retention_days, bool)
            or minimum_retention_days < 30):
        raise ValueError("Audit COMPLIANCE retention must be at least 30 days")
    if (not isinstance(timeout_seconds, int) or isinstance(timeout_seconds, bool)
            or not 1 <= timeout_seconds <= 300):
        raise ValueError("Audit sink timeout must be between 1 and 300 seconds")

    bucket, prefix = _parse_s3_destination(destination_uri)
    envelope, payload_digest = _canonical_payload(event)
    body = json.dumps(
        envelope, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    body_digest = hashlib.sha256(body).hexdigest()
    body_checksum = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    key = f"{prefix + '/' if prefix else ''}audit-events/{event['outbox_event_id']}.json"
    aws = shutil.which("aws")
    if not aws:
        raise RuntimeError("AWS CLI v2 is required for the independent audit sink")
    try:
        identity = subprocess.run(
            [aws, "sts", "get-caller-identity", "--query", "Account", "--output", "text"],
            check=True, capture_output=True, text=True, timeout=timeout_seconds,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Could not verify the audit worker AWS workload identity") from exc
    if identity.stdout.strip() != application_account_id:
        raise RuntimeError("Audit worker AWS identity does not match the configured application account")

    retain_until = (
        datetime.now(timezone.utc) + timedelta(days=minimum_retention_days, minutes=5)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    with tempfile.TemporaryDirectory(prefix="bd-master-audit-") as directory:
        body_path = Path(directory) / "event.json"
        body_path.write_bytes(body)
        body_path.chmod(0o600)
        put_args = [
            aws, "s3api", "put-object",
            "--bucket", bucket, "--key", key, "--body", str(body_path),
            "--expected-bucket-owner", expected_bucket_owner_account_id,
            "--content-type", "application/json",
            "--checksum-algorithm", "SHA256", "--checksum-sha256", body_checksum,
            "--metadata", f"sha256={body_digest},payload-sha256={payload_digest}",
            "--server-side-encryption", "aws:kms", "--ssekms-key-id", kms_key_id,
            "--object-lock-mode", "COMPLIANCE",
            "--object-lock-retain-until-date", retain_until,
            "--if-none-match", "*",
        ]
        try:
            put = subprocess.run(
                put_args, check=True, capture_output=True, text=True,
                timeout=timeout_seconds,
            )
            uploaded = json.loads(put.stdout)
        except subprocess.CalledProcessError:
            # A deterministic event key makes retries idempotent. An existing
            # object is accepted only after its exact digest and lock are checked.
            uploaded = {}
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Audit sink upload timed out") from exc
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Audit sink returned invalid upload metadata") from exc

        version_id = uploaded.get("VersionId") if isinstance(uploaded, dict) else None
        head_args = [
            aws, "s3api", "head-object", "--bucket", bucket, "--key", key,
            "--expected-bucket-owner", expected_bucket_owner_account_id,
            "--checksum-mode", "ENABLED",
        ]
        if isinstance(version_id, str) and version_id and version_id != "null":
            head_args.extend(["--version-id", version_id])
        try:
            head = subprocess.run(
                head_args, check=True, capture_output=True, text=True,
                timeout=timeout_seconds,
            )
            remote = json.loads(head.stdout)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("Audit sink object could not be independently verified") from exc
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Audit sink returned invalid verification metadata") from exc

    if not isinstance(remote, dict):
        raise RuntimeError("Audit sink returned invalid verification metadata")
    metadata = remote.get("Metadata")
    if not isinstance(metadata, dict):
        raise RuntimeError("Audit sink object metadata is invalid")
    try:
        modified = datetime.fromisoformat(remote["LastModified"].replace("Z", "+00:00"))
        actual_retain_until = datetime.fromisoformat(
            remote["ObjectLockRetainUntilDate"].replace("Z", "+00:00")
        )
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("Audit sink object is missing retention metadata") from exc
    if (
        modified.tzinfo is None or actual_retain_until.tzinfo is None
        or remote.get("ObjectLockMode") != "COMPLIANCE"
        or actual_retain_until < modified + timedelta(days=minimum_retention_days)
        or remote.get("ContentLength") != len(body)
        or remote.get("ChecksumSHA256") != body_checksum
        or metadata.get("sha256") != body_digest
        or metadata.get("payload-sha256") != payload_digest
        or remote.get("ServerSideEncryption") != "aws:kms"
        or remote.get("SSEKMSKeyId") != kms_key_id
    ):
        raise RuntimeError("Audit sink object failed integrity, encryption, or COMPLIANCE-retention verification")
    actual_version = remote.get("VersionId")
    if not isinstance(actual_version, str) or not actual_version or actual_version == "null":
        raise RuntimeError("Audit sink did not return a concrete immutable object version")
    return {
        "event_id": event["outbox_event_id"],
        "bucket": bucket,
        "key": key,
        "version_id": actual_version,
        "sha256": body_digest,
        "payload_sha256": payload_digest,
        "kms_key_id": kms_key_id,
        "object_lock_mode": "COMPLIANCE",
        "retained_until": actual_retain_until.isoformat(),
        "status": "AUDIT_EVENT_REMOTE_VERIFIED",
    }

def deliver_audit_outbox_batch(
    repository,
    destination_uri: str,
    *,
    worker_id: str,
    kms_key_id: str,
    application_account_id: str,
    expected_bucket_owner_account_id: str,
    minimum_retention_days: int,
    limit: int = 25,
    lease_seconds: int = 120,
    max_attempts: int = 8,
) -> dict:
    """Deliver a leased batch and acknowledge only independently verified S3 versions."""
    from datetime import timedelta

    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("A stable audit delivery worker ID is required")
    if (not isinstance(lease_seconds, int) or isinstance(lease_seconds, bool)
            or not 30 <= lease_seconds <= 900):
        raise ValueError("Audit delivery lease must be between 30 and 900 seconds")
    if (not isinstance(max_attempts, int) or isinstance(max_attempts, bool)
            or not 1 <= max_attempts <= 20):
        raise ValueError("Audit delivery maximum attempts must be between 1 and 20")

    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    lease_expires_at = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    events = repository.claim_audit_outbox_batch(
        worker_id=worker_id, now=now,
        lease_expires_at=lease_expires_at, limit=limit,
    )
    delivered = retried = dead_lettered = lease_lost = 0

    for event in events:
        event_id = event["outbox_event_id"]
        try:
            remote = upload_audit_event_to_s3(
                dict(event), destination_uri,
                kms_key_id=kms_key_id,
                application_account_id=application_account_id,
                expected_bucket_owner_account_id=expected_bucket_owner_account_id,
                minimum_retention_days=minimum_retention_days,
            )
            acknowledged = repository.acknowledge_audit_outbox_event(
                event_id=event_id,
                worker_id=worker_id,
                sink_receipt=remote["version_id"],
                now=datetime.now(timezone.utc).isoformat(),
            )
            if acknowledged:
                delivered += 1
            else:
                # The sink write is deterministic/idempotent; a later lease
                # can safely verify the same immutable object and acknowledge.
                lease_lost += 1
        except Exception:
            attempt_count = event.get("delivery_attempt_count", 1)
            retry_now_dt = datetime.now(timezone.utc)
            retry_now = retry_now_dt.isoformat()
            if attempt_count >= max_attempts:
                changed = repository.dead_letter_audit_outbox_event(
                    event_id=event_id, worker_id=worker_id,
                    now=retry_now, error_code="AUDIT_SINK_FAILURE",
                    max_attempts=max_attempts,
                )
                dead_lettered += int(changed)
                lease_lost += int(not changed)
            else:
                delay = min(3600, 15 * (2 ** min(max(attempt_count - 1, 0), 8)))
                changed = repository.retry_audit_outbox_event(
                    event_id=event_id, worker_id=worker_id,
                    available_at=(retry_now_dt + timedelta(seconds=delay)).isoformat(),
                    now=retry_now, error_code="AUDIT_SINK_FAILURE",
                )
                retried += int(changed)
                lease_lost += int(not changed)

    return {
        "claimed": len(events),
        "acknowledged": delivered,
        "retry_scheduled": retried,
        "dead_lettered": dead_lettered,
        "lease_lost": lease_lost,
        "status": "PASS" if not (retried or dead_lettered or lease_lost) else "DEGRADED",
    }

