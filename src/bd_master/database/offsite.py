"""Verified upload of locally encrypted backups to S3-compatible storage."""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
from datetime import datetime, timedelta, timezone
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


MAX_S3_PUT_OBJECT_BYTES = 5_000_000_000


def _verified_object_compliance_retention(
    remote: dict, minimum_retention_days: int,
) -> datetime:
    """Require per-object COMPLIANCE retention measured from S3 server time."""
    retain_until_value = remote.get("ObjectLockRetainUntilDate")
    last_modified_value = remote.get("LastModified")
    try:
        retain_until = datetime.fromisoformat(
            retain_until_value.replace("Z", "+00:00")
        ) if isinstance(retain_until_value, str) else None
        last_modified = datetime.fromisoformat(
            last_modified_value.replace("Z", "+00:00")
        ) if isinstance(last_modified_value, str) else None
    except ValueError:
        retain_until = None
        last_modified = None
    minimum_retain_until = (
        last_modified + timedelta(days=minimum_retention_days)
        if last_modified is not None and last_modified.tzinfo is not None
        else None
    )
    if (
        remote.get("ObjectLockMode") != "COMPLIANCE"
        or retain_until is None
        or retain_until.tzinfo is None
        or minimum_retain_until is None
        or retain_until < minimum_retain_until
    ):
        raise RuntimeError("Remote backup object is not protected by the required COMPLIANCE retention period")
    return retain_until


def upload_encrypted_backup_to_s3(
    backup_path: str | Path,
    destination_uri: str,
    *,
    kms_key_id: str | None = None,
    timeout_seconds: int = 180,
    minimum_retention_days: int = 30,
) -> dict:
    """Upload a securely opened GPG backup and verify integrity, SSE and COMPLIANCE retention."""
    import os

    from bd_master.database.backup import _open_regular_file, _fd_path

    source_input = Path(backup_path)
    if source_input.suffix.lower() != ".gpg":
        raise ValueError("Only an existing .gpg encrypted backup can be uploaded")
    if timeout_seconds < 1 or timeout_seconds > 900:
        raise ValueError("timeout_seconds must be between 1 and 900")
    if not isinstance(minimum_retention_days, int) or isinstance(minimum_retention_days, bool) or minimum_retention_days < 30:
        raise ValueError("minimum_retention_days must be an integer of at least 30")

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

    source_parent_fd, source_fd, _, source = _open_regular_file(backup_path)
    try:
        source_stat = os.fstat(source_fd)
        source_identity = (
            source_stat.st_dev, source_stat.st_ino, source_stat.st_size,
            source_stat.st_mtime_ns, source_stat.st_ctime_ns,
        )
        if source_stat.st_size < 1:
            raise ValueError("Encrypted backup source must not be empty")
        if source_stat.st_size > MAX_S3_PUT_OBJECT_BYTES:
            raise ValueError("Encrypted backup exceeds the 5 GB single-request S3 upload limit")
        size = source_stat.st_size
        expected_sse = "aws:kms" if kms_key_id else "AES256"

        aws = shutil.which("aws")
        if not aws:
            raise RuntimeError("AWS CLI v2 is required for off-site backup upload")
        verify_s3_backup_bucket_protection(
            parsed.netloc, minimum_retention_days=minimum_retention_days,
            timeout_seconds=min(timeout_seconds, 300),
        )
        with os.fdopen(os.dup(source_fd), "rb") as backup_file:
            digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
        checksum_sha256 = base64.b64encode(bytes.fromhex(digest)).decode("ascii")
        # dup() shares the underlying file offset. Rewind the anchored source
        # descriptor before the AWS CLI reopens /proc/self/fd/<n> for upload.
        os.lseek(source_fd, 0, os.SEEK_SET)
        after_hash = os.fstat(source_fd)
        if (
            after_hash.st_dev, after_hash.st_ino, after_hash.st_size,
            after_hash.st_mtime_ns, after_hash.st_ctime_ns,
        ) != source_identity:
            raise RuntimeError("Encrypted backup source changed during hashing")

        put_args = [
            aws, "s3api", "put-object",
            "--bucket", parsed.netloc,
            "--key", parsed.path.lstrip("/"),
            "--body", _fd_path(source_fd),
            "--metadata", f"sha256={digest}",
            "--checksum-algorithm", "SHA256",
            "--server-side-encryption", expected_sse,
        ]
        if kms_key_id:
            put_args.extend(["--ssekms-key-id", kms_key_id])

        current_source = os.fstat(source_fd)
        if (
            current_source.st_dev, current_source.st_ino, current_source.st_size,
            current_source.st_mtime_ns, current_source.st_ctime_ns,
        ) != source_identity:
            raise RuntimeError("Encrypted backup source changed before upload")

        try:
            uploaded = subprocess.run(
                put_args, check=True, capture_output=True, text=True,
                timeout=timeout_seconds, pass_fds=(source_fd,),
            )
            after_upload = os.fstat(source_fd)
            if (
                after_upload.st_dev, after_upload.st_ino, after_upload.st_size,
                after_upload.st_mtime_ns, after_upload.st_ctime_ns,
            ) != source_identity:
                raise RuntimeError("Encrypted backup source changed during upload")
            try:
                upload_metadata = json.loads(uploaded.stdout)
            except (TypeError, json.JSONDecodeError) as exc:
                raise RuntimeError("Object storage returned invalid upload metadata") from exc
            if not isinstance(upload_metadata, dict):
                raise RuntimeError("Object storage returned invalid upload metadata")
            if upload_metadata.get("ChecksumSHA256") != checksum_sha256:
                raise RuntimeError("S3 upload response checksum does not match the encrypted backup")
            version_id = upload_metadata.get("VersionId")
            if (
                not isinstance(version_id, str)
                or not version_id
                or version_id == "null"
            ):
                raise RuntimeError("S3 upload did not return a concrete object VersionId")

            head_args = [
                aws, "s3api", "head-object",
                "--bucket", parsed.netloc,
                "--key", parsed.path.lstrip("/"),
                "--version-id", version_id,
                "--checksum-mode", "ENABLED",
            ]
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
        if not isinstance(remote, dict):
            raise RuntimeError("Object storage returned an invalid verification response")

        metadata = remote.get("Metadata") or {}
        if not isinstance(metadata, dict):
            raise RuntimeError("Object storage returned invalid backup metadata")
        remote_version_id = remote.get("VersionId")
        retain_until = _verified_object_compliance_retention(remote, minimum_retention_days)
        if (
            remote_version_id != version_id
            or remote.get("ContentLength") != size
            or metadata.get("sha256") != digest
            or remote.get("ChecksumSHA256") != checksum_sha256
            or remote.get("ServerSideEncryption") != expected_sse
        ):
            raise RuntimeError("Remote backup verification failed: VersionId, size, SHA-256 metadata, or server-side encryption mismatch")
        return {
            "local_backup": str(source),
            "remote_uri": destination_uri,
            "version_id": version_id,
            "size_bytes": size,
            "sha256": digest,
            "checksum_sha256": checksum_sha256,
            "server_side_encryption": expected_sse,
            "object_lock_mode": "COMPLIANCE",
            "retained_until": retain_until.isoformat(),
            "minimum_retention_days": minimum_retention_days,
            "status": "OFFSITE_BACKUP_VERIFIED",
            "remote_verified": True,
        }
    finally:
        os.close(source_fd)
        os.close(source_parent_fd)



def download_verified_backup_from_s3(
    source_uri: str,
    destination_path: str | Path,
    *,
    timeout_seconds: int = 180,
    overwrite: bool = False,
    minimum_retention_days: int = 30,
) -> dict:
    """Download, verify and atomically publish a protected S3 backup without following path symlinks."""
    import os
    import stat
    import tempfile

    from bd_master.database.backup import (
        _fsync_directory,
        _fsync_published_file,
        _open_parent_directory,
        _reject_existing_symlink,
    )

    parsed = urlsplit(source_uri)
    if (
        parsed.scheme != "s3" or not parsed.netloc or not parsed.path.strip("/")
        or parsed.username or parsed.password or parsed.query or parsed.fragment
        or any(part in {".", ".."} for part in parsed.path.split("/"))
    ):
        raise ValueError("Source must be an exact s3://bucket/key URI")
    if timeout_seconds < 1 or timeout_seconds > 900:
        raise ValueError("timeout_seconds must be between 1 and 900")
    if not isinstance(minimum_retention_days, int) or isinstance(minimum_retention_days, bool) or minimum_retention_days < 30:
        raise ValueError("minimum_retention_days must be an integer of at least 30")

    if Path(destination_path).suffix.lower() != ".gpg":
        raise ValueError("Downloaded backup destination must use the .gpg suffix")
    destination_parent_fd, destination_name, destination = _open_parent_directory(
        destination_path, create=True,
    )
    work_fd = None
    try:
        _reject_existing_symlink(destination_parent_fd, destination_name, destination)
        try:
            existing = os.stat(destination_name, dir_fd=destination_parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if not stat.S_ISREG(existing.st_mode):
                raise ValueError("Download destination must be a regular file")
            if not overwrite:
                raise FileExistsError(f"Download destination already exists: {destination}")

        aws = shutil.which("aws")
        if not aws:
            raise RuntimeError("AWS CLI v2 is required for off-site backup download")

        head_args = [
            aws, "s3api", "head-object", "--bucket", parsed.netloc,
            "--key", parsed.path.lstrip("/"),
        ]
        try:
            head = subprocess.run(
                head_args, check=True, capture_output=True, text=True,
                timeout=timeout_seconds,
            )
            remote = json.loads(head.stdout)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("Could not inspect remote backup object") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Remote backup inspection timed out") from exc
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Object storage returned an invalid metadata response") from exc
        if not isinstance(remote, dict):
            raise RuntimeError("Object storage returned an invalid metadata response")

        metadata = remote.get("Metadata") or {}
        if not isinstance(metadata, dict):
            raise RuntimeError("Object storage returned invalid backup metadata")
        expected_digest = metadata.get("sha256")
        expected_size = remote.get("ContentLength")
        version_id = remote.get("VersionId")
        if (
            not isinstance(version_id, str)
            or not version_id
            or version_id == "null"
            or not isinstance(expected_digest, str)
            or len(expected_digest) != 64
            or any(char not in "0123456789abcdef" for char in expected_digest.lower())
            or not isinstance(expected_size, int)
            or isinstance(expected_size, bool)
            or expected_size < 1
            or remote.get("ServerSideEncryption") not in {"AES256", "aws:kms"}
        ):
            raise RuntimeError("Remote object is missing a valid version ID, backup digest, size, or encryption metadata")
        retain_until = _verified_object_compliance_retention(remote, minimum_retention_days)

        with tempfile.TemporaryDirectory(
            prefix=".bd-master-download-", dir=f"/proc/self/fd/{destination_parent_fd}",
        ) as workdir:
            work_fd = os.open(workdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            temporary_name = "download.gpg"
            temporary_fd = os.open(
                temporary_name, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
                0o600, dir_fd=work_fd,
            )
            os.close(temporary_fd)
            temporary_path = f"/proc/self/fd/{work_fd}/{temporary_name}"
            try:
                downloaded = subprocess.run(
                    [
                        aws, "s3api", "get-object",
                        "--bucket", parsed.netloc,
                        "--key", parsed.path.lstrip("/"),
                        "--version-id", version_id,
                        temporary_path,
                    ],
                    check=True, capture_output=True, text=True,
                    timeout=timeout_seconds, pass_fds=(work_fd,),
                )
                try:
                    download_metadata = json.loads(downloaded.stdout)
                except (TypeError, json.JSONDecodeError) as exc:
                    raise RuntimeError("S3 returned invalid versioned-download metadata") from exc
                if not isinstance(download_metadata, dict) or download_metadata.get("VersionId") != version_id:
                    raise RuntimeError("S3 downloaded a different object version than the verified version")
            except subprocess.CalledProcessError as exc:
                raise RuntimeError("Off-site backup download failed") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Off-site backup download timed out") from exc

            verified_fd = os.open(temporary_name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=work_fd)
            try:
                if not stat.S_ISREG(os.fstat(verified_fd).st_mode):
                    raise ValueError("Downloaded backup must be a regular file")
                actual_size = os.fstat(verified_fd).st_size
                with os.fdopen(os.dup(verified_fd), "rb") as backup_file:
                    actual_digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
            finally:
                os.close(verified_fd)
            if actual_size != expected_size or actual_digest != expected_digest.lower():
                raise RuntimeError("Downloaded backup failed remote size or SHA-256 verification")

            os.chmod(temporary_name, 0o600, dir_fd=work_fd, follow_symlinks=False)
            _fsync_published_file(work_fd, temporary_name)
            if overwrite:
                os.replace(
                    temporary_name, destination_name,
                    src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                )
            else:
                try:
                    os.link(
                        temporary_name, destination_name,
                        src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                        follow_symlinks=False,
                    )
                except FileExistsError:
                    raise FileExistsError(
                        f"Download destination already exists: {destination}"
                    ) from None
                os.unlink(temporary_name, dir_fd=work_fd)
            _fsync_directory(destination_parent_fd)

        return {
            "remote_uri": source_uri,
            "version_id": version_id,
            "local_backup": str(destination),
            "size_bytes": actual_size,
            "sha256": actual_digest,
            "server_side_encryption": remote["ServerSideEncryption"],
            "object_lock_mode": "COMPLIANCE",
            "retained_until": retain_until.isoformat(),
            "minimum_retention_days": minimum_retention_days,
            "status": "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED",
            "remote_verified": True,
        }
    finally:
        if work_fd is not None:
            os.close(work_fd)
        os.close(destination_parent_fd)


def verify_s3_backup_bucket_protection(
    bucket: str,
    *,
    minimum_retention_days: int = 30,
    timeout_seconds: int = 30,
) -> dict:
    """Read-only preflight for S3 versioning and default COMPLIANCE object retention."""
    if (
        not isinstance(bucket, str)
        or not bucket
        or "/" in bucket
        or ":" in bucket
        or bucket.startswith(".")
        or bucket.endswith(".")
        or ".." in bucket
    ):
        raise ValueError("A valid S3 bucket name is required")
    if not isinstance(minimum_retention_days, int) or isinstance(minimum_retention_days, bool) or minimum_retention_days < 30:
        raise ValueError("minimum_retention_days must be an integer of at least 30")
    if timeout_seconds < 1 or timeout_seconds > 300:
        raise ValueError("timeout_seconds must be between 1 and 300")

    aws = shutil.which("aws")
    if not aws:
        raise RuntimeError("AWS CLI v2 is required for S3 backup protection checks")

    try:
        versioning_result = subprocess.run(
            [aws, "s3api", "get-bucket-versioning", "--bucket", bucket],
            check=True, capture_output=True, text=True, timeout=timeout_seconds,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Could not verify S3 backup bucket versioning") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("S3 backup bucket versioning check timed out") from exc

    try:
        versioning = json.loads(versioning_result.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("S3 returned invalid bucket-versioning metadata") from exc
    if not isinstance(versioning, dict):
        raise RuntimeError("S3 returned invalid bucket-versioning metadata")
    if versioning.get("Status") != "Enabled":
        raise RuntimeError("S3 backup bucket versioning is not enabled")

    try:
        lock_result = subprocess.run(
            [aws, "s3api", "get-object-lock-configuration", "--bucket", bucket],
            check=True, capture_output=True, text=True, timeout=timeout_seconds,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Could not verify S3 Object Lock configuration") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("S3 Object Lock configuration check timed out") from exc

    try:
        lock = json.loads(lock_result.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("S3 returned invalid Object Lock metadata") from exc
    if not isinstance(lock, dict):
        raise RuntimeError("S3 returned invalid Object Lock metadata")

    configuration = lock.get("ObjectLockConfiguration") or {}
    if not isinstance(configuration, dict):
        raise RuntimeError("S3 returned invalid Object Lock configuration")
    if configuration.get("ObjectLockEnabled") != "Enabled":
        raise RuntimeError("S3 Object Lock is not enabled for the backup bucket")
    rule = configuration.get("Rule") or {}
    if not isinstance(rule, dict):
        raise RuntimeError("S3 returned invalid Object Lock rule")
    retention = rule.get("DefaultRetention") or {}
    if not isinstance(retention, dict):
        raise RuntimeError("S3 returned invalid default retention metadata")
    mode = retention.get("Mode")
    days = retention.get("Days")
    years = retention.get("Years")
    if mode != "COMPLIANCE":
        raise RuntimeError("S3 default object retention must use COMPLIANCE mode")
    if years is not None:
        if not isinstance(years, int) or isinstance(years, bool) or years < 1:
            raise RuntimeError("S3 COMPLIANCE retention period is invalid")
        effective_days = years * 365
    elif isinstance(days, int) and days >= minimum_retention_days:
        effective_days = days
    else:
        raise RuntimeError("S3 COMPLIANCE retention is shorter than the configured minimum")

    return {
        "bucket": bucket,
        "versioning": "ENABLED",
        "object_lock": "ENABLED",
        "retention_mode": "COMPLIANCE",
        "minimum_retention_days": minimum_retention_days,
        "configured_retention_days": effective_days,
        "status": "OFFSITE_BUCKET_PROTECTION_VERIFIED",
    }
