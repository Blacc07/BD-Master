"""Verified upload of locally encrypted backups to S3-compatible storage."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


def upload_encrypted_backup_to_s3(
    backup_path: str | Path,
    destination_uri: str,
    *,
    kms_key_id: str | None = None,
    timeout_seconds: int = 180,
) -> dict:
    """Upload a GPG-encrypted backup and verify remote size, digest and SSE mode.

    AWS credentials are obtained only through the AWS CLI credential chain
    (role, workload identity, profile, or environment); they are never accepted
    as arguments or persisted by this function.
    """
    source_input = Path(backup_path)
    if source_input.is_symlink():
        raise ValueError("Encrypted backup source must not be a symbolic link")
    source = source_input.resolve()
    if not source.is_file() or source.suffix.lower() != ".gpg":
        raise ValueError("Only an existing .gpg encrypted backup can be uploaded")
    if timeout_seconds < 1 or timeout_seconds > 900:
        raise ValueError("timeout_seconds must be between 1 and 900")

    parsed = urlsplit(destination_uri)
    if (
        parsed.scheme != "s3"
        or not parsed.netloc
        or not parsed.path.strip("/")
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or any(part in {".", ".."} for part in parsed.path.split("/"))
    ):
        raise ValueError("Destination must be an exact s3://bucket/key URI")

    aws = shutil.which("aws")
    if not aws:
        raise RuntimeError("AWS CLI v2 is required for off-site backup upload")
    with source.open("rb") as backup_file:
        digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
    size = source.stat().st_size
    expected_sse = "aws:kms" if kms_key_id else "AES256"

    upload_args = [
        aws, "s3", "cp", str(source), destination_uri,
        "--only-show-errors", "--no-progress",
        "--metadata", f"sha256={digest}",
    ]
    if kms_key_id:
        upload_args.extend(["--sse", "aws:kms", "--sse-kms-key-id", kms_key_id])
    else:
        upload_args.extend(["--sse", "AES256"])

    head_args = [aws, "s3api", "head-object", "--bucket", parsed.netloc,
                 "--key", parsed.path.lstrip("/")]

    try:
        subprocess.run(
            upload_args, check=True, capture_output=True, text=True,
            timeout=timeout_seconds,
        )
        head = subprocess.run(
            head_args, check=True, capture_output=True, text=True,
            timeout=timeout_seconds,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Off-site backup upload or remote verification failed") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Off-site backup upload or verification timed out") from exc

    try:
        remote = json.loads(head.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Object storage returned an invalid verification response") from exc

    metadata = remote.get("Metadata") or {}
    if (
        remote.get("ContentLength") != size
        or metadata.get("sha256") != digest
        or remote.get("ServerSideEncryption") != expected_sse
    ):
        raise RuntimeError("Remote backup verification failed: size, SHA-256 metadata, or server-side encryption mismatch")

    return {
        "local_backup": str(source),
        "remote_uri": destination_uri,
        "size_bytes": size,
        "sha256": digest,
        "server_side_encryption": expected_sse,
        "status": "OFFSITE_BACKUP_VERIFIED",
        "remote_verified": True,
    }
