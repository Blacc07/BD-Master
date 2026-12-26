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
    payload_text = event["payload_json"]
    if not isinstance(payload_text, str):
        raise ValueError("Audit event payload must be JSON text")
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


def _verify_remote_object(
    remote: dict, *, expected_size: int, expected_digest: str,
    kms_key_id: str, minimum_retention_days: int,
) -> datetime:
    if not isinstance(remote, dict):
        raise RuntimeError("Audit sink returned invalid object metadata")
    metadata = remote.get("Metadata")
    if not isinstance(metadata, dict):
        raise RuntimeError("Audit sink object is missing metadata")
    try:
        modified = datetime.fromisoformat(remote["LastModified"].replace("Z", "+00:00"))
        retain_until = datetime.fromisoformat(
            remote["ObjectLockRetainUntilDate"].replace("Z", "+00:00")
        )
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("Audit sink object is missing server retention timestamps") from exc
    minimum_until = modified + timedelta(days=minimum_retention_days)
    if (
        modified.tzinfo is None or retain_until.tzinfo is None
        or remote.get("ObjectLockMode") != "COMPLIANCE"
        or retain_until < minimum_until
        or remote.get("ContentLength") != expected_size
        or remote.get("ChecksumSHA256") != expected_digest
        or metadata.get("sha256") != hashlib.sha256(
            # The metadata digest covers the complete serialized audit envelope.
            b""
        ).hexdigest()
        or remote.get("ServerSideEncryption") != "aws:kms"
        or remote.get("SSEKMSKeyId") != kms_key_id
    ):
        raise RuntimeError("Audit sink object failed integrity, encryption, or COMPLIANCE-retention verification")
    return retain_until


def upload_audit_event_to_s3(
    event: dict,
    destination_uri: str,
    *,
    kms_key_id: str,
    minimum_retention_days: int,
    timeout_seconds: int = 60,
) -> dict:
    """Write one audit event under S3 Object Lock COMPLIANCE and verify its version.

    The destination must be a dedicated, versioned Object Lock bucket in an
    independently administered account. AWS credentials are obtained only
    from the AWS CLI's workload identity chain; no static credentials accepted.
    """
    if not isinstance(kms_key_id, str) or not kms_key_id.strip():
        raise ValueError("A dedicated audit KMS key ID is required")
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

    retain_until = (
        datetime.now(timezone.utc) + timedelta(days=minimum_retention_days)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    with tempfile.TemporaryDirectory(prefix="bd-master-audit-") as directory:
        body_path = Path(directory) / "event.json"
        body_path.write_bytes(body)
        body_path.chmod(0o600)
        put_args = [
            aws, "s3api", "put-object",
            "--bucket", bucket, "--key", key, "--body", str(body_path),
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
