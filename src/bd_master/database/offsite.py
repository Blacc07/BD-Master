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
    """Upload a securely opened GPG backup and verify remote size, digest and SSE mode."""
    import os

    from bd_master.database.backup import _open_regular_file, _fd_path

    source_input = Path(backup_path)
    if source_input.suffix.lower() != ".gpg":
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

    source_parent_fd, source_fd, _, source = _open_regular_file(backup_path)
    try:
        source_stat = os.fstat(source_fd)
        if source_stat.st_size < 1:
            raise ValueError("Encrypted backup source must not be empty")
        with os.fdopen(os.dup(source_fd), "rb") as backup_file:
            digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
        size = source_stat.st_size
        expected_sse = "aws:kms" if kms_key_id else "AES256"

        upload_args = [
            aws, "s3", "cp", _fd_path(source_fd), destination_uri,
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
                timeout=timeout_seconds, pass_fds=(source_fd,),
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
    finally:
        os.close(source_fd)
        os.close(source_parent_fd)



def download_verified_backup_from_s3(
    source_uri: str,
    destination_path: str | Path,
    *,
    timeout_seconds: int = 180,
    overwrite: bool = False,
) -> dict:
    """Download, verify and atomically publish an S3 backup without following path symlinks."""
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

        expected_digest = (remote.get("Metadata") or {}).get("sha256")
        expected_size = remote.get("ContentLength")
        if (
            not isinstance(expected_digest, str)
            or len(expected_digest) != 64
            or any(char not in "0123456789abcdef" for char in expected_digest.lower())
            or not isinstance(expected_size, int)
            or expected_size < 1
            or remote.get("ServerSideEncryption") not in {"AES256", "aws:kms"}
        ):
            raise RuntimeError("Remote object is missing valid backup digest, size, or encryption metadata")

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
                subprocess.run(
                    [aws, "s3", "cp", source_uri, temporary_path,
                     "--only-show-errors", "--no-progress"],
                    check=True, capture_output=True, text=True,
                    timeout=timeout_seconds, pass_fds=(work_fd,),
                )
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
            "local_backup": str(destination),
            "size_bytes": actual_size,
            "sha256": actual_digest,
            "server_side_encryption": remote["ServerSideEncryption"],
            "status": "OFFSITE_BACKUP_DOWNLOADED_AND_VERIFIED",
            "remote_verified": True,
        }
    finally:
        if work_fd is not None:
            os.close(work_fd)
        os.close(destination_parent_fd)
