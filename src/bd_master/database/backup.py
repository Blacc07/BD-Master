"""Consistent SQLite backup and integrity verification utilities."""
from __future__ import annotations

import errno
import os
import sqlite3
import stat
import tempfile
from pathlib import Path


def _open_parent_directory(path: str | Path, *, create: bool = False) -> tuple[int, str, Path]:
    """Open every parent component without following symlinks; return an anchored dir fd."""
    raw = Path(path)
    if ".." in raw.parts:
        raise ValueError("Database paths must not contain parent-directory traversal")
    absolute = Path(os.path.abspath(os.fspath(raw)))
    if not absolute.name or absolute.name in {".", ".."}:
        raise ValueError("Database path must name a file")
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise RuntimeError("Race-resistant database file operations require POSIX dir_fd and O_NOFOLLOW support")
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    parts = absolute.parts
    if len(parts) >= 5 and parts[:4] == ("/", "proc", "self", "fd") and parts[4].isdigit():
        current = os.dup(int(parts[4]))
        if not stat.S_ISDIR(os.fstat(current).st_mode):
            os.close(current)
            raise ValueError("Anchored path descriptor is not a directory")
        components = parts[5:-1]
    else:
        current = os.open(absolute.anchor or "/", flags)
        components = parts[1:-1]
    try:
        for component in components:
            try:
                child = os.open(component, flags, dir_fd=current)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(component, mode=0o700, dir_fd=current)
                child = os.open(component, flags, dir_fd=current)
            os.close(current)
            current = child
        return current, absolute.name, absolute
    except BaseException:
        os.close(current)
        raise


def _open_regular_file(path: str | Path) -> tuple[int, int, str, Path]:
    raw = Path(path)
    if len(raw.parts) == 5 and raw.parts[:4] == ("/", "proc", "self", "fd") and raw.parts[4].isdigit():
        fd = os.dup(int(raw.parts[4]))
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError(f"Database path must be a regular file: {raw}")
        return os.open(".", os.O_RDONLY | os.O_DIRECTORY), fd, raw.name, raw
    parent_fd, name, absolute = _open_parent_directory(path)
    try:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Database path must not be a symbolic link: {absolute}") from exc
            raise
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError(f"Database path must be a regular file: {absolute}")
        return parent_fd, fd, name, absolute
    except BaseException:
        os.close(parent_fd)
        raise


def _fd_path(fd: int) -> str:
    proc_path = f"/proc/self/fd/{fd}"
    if not os.path.exists(proc_path):
        raise RuntimeError("This platform requires /proc/self/fd for race-resistant SQLite/GPG access")
    return proc_path


def _fsync_published_file(parent_fd: int, name: str) -> None:
    """Flush a completed regular file and its containing directory to stable storage."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Published database artifact must be a regular file")
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_directory(fd: int) -> None:
    """Persist directory-entry changes after atomic publication."""
    os.fsync(fd)


def _reject_existing_symlink(parent_fd: int, name: str, display: Path) -> None:
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"Database target must not be a symbolic link: {display}")




class DatabaseIntegrityError(RuntimeError):
    """A database or backup failed SQLite integrity validation."""


def verify_database(database_path: str | Path) -> dict:
    """Verify an opened regular database file without following path symlinks."""
    parent_fd, fd, _, path = _open_regular_file(database_path)
    try:
        uri = f"file:{_fd_path(fd)}?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
            foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        os.close(fd)
        os.close(parent_fd)
    integrity = [row[0] for row in integrity_rows]
    if integrity != ["ok"] or foreign_key_rows:
        raise DatabaseIntegrityError(
            f"Database integrity failed: integrity={integrity!r}, foreign_key_violations={len(foreign_key_rows)}"
        )
    return {
        "database": str(path),
        "integrity": "ok",
        "foreign_key_violations": 0,
        "status": "HEALTHY",
    }


def backup_database(source_path: str | Path, destination_path: str | Path) -> dict:
    """Create a consistent backup from an anchored source and atomically publish it."""
    source_parent_fd, source_fd, _, source = _open_regular_file(source_path)
    destination_parent_fd = None
    try:
        destination_parent_fd, destination_name, destination = _open_parent_directory(
            destination_path, create=True,
        )
        _reject_existing_symlink(destination_parent_fd, destination_name, destination)
        source_stat = os.fstat(source_fd)
        try:
            target_stat = os.stat(destination_name, dir_fd=destination_parent_fd, follow_symlinks=False)
            if (source_stat.st_dev, source_stat.st_ino) == (target_stat.st_dev, target_stat.st_ino):
                raise ValueError("Backup destination must differ from the source database")
        except FileNotFoundError:
            pass

        # Keep SQLite's working files in a private directory anchored to the
        # already-open destination directory, not in a shared writable folder.
        with tempfile.TemporaryDirectory(
            prefix=".bd-master-backup-", dir=f"/proc/self/fd/{destination_parent_fd}",
        ) as workdir:
            work_fd = os.open(workdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                temporary_name = "snapshot.sqlite3"
                temporary_fd = os.open(
                    temporary_name, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
                    0o600, dir_fd=work_fd,
                )
                os.close(temporary_fd)
                temporary_path = f"/proc/self/fd/{work_fd}/{temporary_name}"
                with sqlite3.connect(f"file:{_fd_path(source_fd)}?mode=ro", uri=True) as source_connection:
                    with sqlite3.connect(temporary_path) as backup_connection:
                        source_connection.backup(backup_connection)
                        integrity = backup_connection.execute("PRAGMA integrity_check").fetchall()
                        foreign_keys = backup_connection.execute("PRAGMA foreign_key_check").fetchall()
                        if [row[0] for row in integrity] != ["ok"] or foreign_keys:
                            raise DatabaseIntegrityError(
                                "Created backup failed integrity or foreign-key validation"
                            )
                _fsync_published_file(work_fd, temporary_name)
                os.replace(
                    temporary_name, destination_name,
                    src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                )
                _fsync_directory(destination_parent_fd)
            finally:
                os.close(work_fd)

        return {
            "source": str(source),
            "backup": str(destination),
            "integrity": "ok",
            "foreign_key_violations": 0,
            "status": "BACKUP_CREATED",
        }
    finally:
        os.close(source_fd)
        os.close(source_parent_fd)
        if destination_parent_fd is not None:
            os.close(destination_parent_fd)



def _validate_backup_passphrase(passphrase: str) -> None:
    """Validate a GPG --passphrase-fd value before opening or publishing files."""
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise ValueError("A non-empty backup encryption passphrase is required")
    # GPG reads --passphrase-fd input as a line. Embedded line endings would
    # silently truncate the intended secret and make operator input ambiguous.
    if "\n" in passphrase or "\r" in passphrase or "\x00" in passphrase:
        raise ValueError("Backup encryption passphrases must not contain newline or NUL characters")


def backup_database_encrypted(
    source_path: str | Path,
    destination_path: str | Path,
    passphrase: str,
) -> dict:
    """Create and verify an encrypted backup, then publish through an anchored directory fd."""
    import shutil
    import subprocess

    _validate_backup_passphrase(passphrase)
    gpg = shutil.which("gpg")
    if not gpg:
        raise RuntimeError("GPG is required for encrypted backups but was not found")

    destination_parent_fd, destination_name, destination = _open_parent_directory(
        destination_path, create=True,
    )
    source_parent_fd = source_fd = None
    work_fd = None
    try:
        _reject_existing_symlink(destination_parent_fd, destination_name, destination)
        source_parent_fd, source_fd, _, source = _open_regular_file(source_path)
        source_stat = os.fstat(source_fd)
        try:
            target_stat = os.stat(destination_name, dir_fd=destination_parent_fd, follow_symlinks=False)
            if (source_stat.st_dev, source_stat.st_ino) == (target_stat.st_dev, target_stat.st_ino):
                raise ValueError("Backup destination must differ from the source database")
        except FileNotFoundError:
            pass

        with tempfile.TemporaryDirectory(
            prefix=".bd-master-backup-", dir=f"/proc/self/fd/{destination_parent_fd}",
        ) as workdir:
            work_fd = os.open(workdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            plaintext = f"/proc/self/fd/{work_fd}/database.sqlite3"
            encrypted = f"/proc/self/fd/{work_fd}/database.sqlite3.gpg"
            restored = f"/proc/self/fd/{work_fd}/verification.sqlite3"

            backup_result = backup_database(_fd_path(source_fd), plaintext)
            secret_input = passphrase.encode("utf-8") + b"\n"
            try:
                subprocess.run(
                    [
                        gpg, "--batch", "--yes", "--no-symkey-cache",
                        "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                        "--symmetric", "--cipher-algo", "AES256",
                        "--output", encrypted, plaintext,
                    ],
                    input=secret_input, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, check=True, timeout=90, pass_fds=(work_fd,),
                )
                subprocess.run(
                    [
                        gpg, "--batch", "--yes", "--no-symkey-cache",
                        "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                        "--decrypt", "--output", restored, encrypted,
                    ],
                    input=secret_input, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, check=True, timeout=90, pass_fds=(work_fd,),
                )
            except subprocess.CalledProcessError as exc:
                raise RuntimeError("GPG encryption or verification failed") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("GPG encryption or verification timed out") from exc

            verification = verify_database(restored)
            os.chmod(encrypted, 0o600)
            _fsync_published_file(work_fd, "database.sqlite3.gpg")
            try:
                os.replace(
                    "database.sqlite3.gpg", destination_name,
                    src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                )
                _fsync_directory(destination_parent_fd)
            finally:
                os.close(work_fd)
                work_fd = None

        return {
            "source": str(source),
            "backup": str(destination),
            "encryption": "GPG AES-256",
            "integrity": verification["integrity"],
            "foreign_key_violations": verification["foreign_key_violations"],
            "status": "ENCRYPTED_BACKUP_CREATED",
            "plaintext_temporary_removed": True,
            "source_backup_status": backup_result["status"],
        }
    finally:
        if work_fd is not None:
            os.close(work_fd)
        if source_fd is not None:
            os.close(source_fd)
        if source_parent_fd is not None:
            os.close(source_parent_fd)
        os.close(destination_parent_fd)


def restore_database_encrypted(
    encrypted_path: str | Path,
    destination_path: str | Path,
    passphrase: str,
    *,
    overwrite: bool = False,
) -> dict:
    """Decrypt and verify an anchored encrypted source before atomic publication."""
    import shutil
    import subprocess

    _validate_backup_passphrase(passphrase)
    gpg = shutil.which("gpg")
    if not gpg:
        raise RuntimeError("GPG is required for encrypted restores but was not found")

    source_parent_fd, source_fd, _, encrypted = _open_regular_file(encrypted_path)
    destination_parent_fd = None
    work_fd = None
    try:
        destination_parent_fd, destination_name, destination = _open_parent_directory(
            destination_path, create=True,
        )
        _reject_existing_symlink(destination_parent_fd, destination_name, destination)
        source_stat = os.fstat(source_fd)
        try:
            target_stat = os.stat(destination_name, dir_fd=destination_parent_fd, follow_symlinks=False)
            if (source_stat.st_dev, source_stat.st_ino) == (target_stat.st_dev, target_stat.st_ino):
                raise ValueError("Restore destination must differ from encrypted backup")
            if not overwrite:
                raise FileExistsError(
                    f"Restore destination already exists: {destination}; pass overwrite=True to replace it"
                )
        except FileNotFoundError:
            pass

        with tempfile.TemporaryDirectory(
            prefix=".bd-master-restore-", dir=f"/proc/self/fd/{destination_parent_fd}",
        ) as workdir:
            work_fd = os.open(workdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            plaintext = f"/proc/self/fd/{work_fd}/restored.sqlite3"
            try:
                subprocess.run(
                    [gpg, "--batch", "--yes", "--no-symkey-cache", "--pinentry-mode", "loopback",
                     "--passphrase-fd", "0", "--decrypt", "--output", plaintext, _fd_path(source_fd)],
                    input=passphrase.encode("utf-8") + b"\n", stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, check=True, timeout=90, pass_fds=(source_fd, work_fd),
                )
            except subprocess.CalledProcessError as exc:
                raise RuntimeError("Encrypted backup could not be decrypted; destination was not changed") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Encrypted backup restore timed out; destination was not changed") from exc
            verification = verify_database(plaintext)
            os.chmod(plaintext, 0o600)
            _fsync_published_file(work_fd, "restored.sqlite3")
            try:
                if overwrite:
                    os.replace(
                        "restored.sqlite3", destination_name,
                        src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                    )
                else:
                    try:
                        os.link(
                            "restored.sqlite3", destination_name,
                            src_dir_fd=work_fd, dst_dir_fd=destination_parent_fd,
                            follow_symlinks=False,
                        )
                    except FileExistsError:
                        raise FileExistsError(
                            f"Restore destination already exists: {destination}; pass overwrite=True to replace it"
                        ) from None
                _fsync_directory(destination_parent_fd)
            finally:
                os.close(work_fd)
                work_fd = None

        return {
            "backup": str(encrypted), "database": str(destination),
            "integrity": verification["integrity"],
            "foreign_key_violations": verification["foreign_key_violations"],
            "status": "DATABASE_RESTORED",
            "overwrote_existing_destination": bool(overwrite),
            "plaintext_temporary_removed": True,
        }
    finally:
        if work_fd is not None:
            os.close(work_fd)
        os.close(source_fd)
        os.close(source_parent_fd)
        if destination_parent_fd is not None:
            os.close(destination_parent_fd)


def plan_backup_retention(
    directory: str | Path,
    *,
    prefix: str = "bd-master-",
    suffix: str = ".sqlite3.gpg",
    retain_days: int = 30,
    keep_latest: int = 7,
    now: float | None = None,
    apply: bool = False,
) -> dict:
    """Preview or apply retention using an anchored, no-follow directory descriptor."""
    import time

    if not prefix or Path(prefix).name != prefix or not suffix or Path(suffix).name != suffix:
        raise ValueError("Backup prefix and suffix must be simple filename fragments")
    if retain_days < 1 or keep_latest < 1:
        raise ValueError("retain_days and keep_latest must both be at least 1")

    root_fd, _, _ = _open_parent_directory(Path(directory) / ".bd-master-retention-anchor")
    root = Path(os.path.abspath(os.fspath(directory)))
    try:
        current = time.time() if now is None else float(now)
        cutoff = current - retain_days * 86400
        candidates = []
        for name in os.listdir(root_fd):
            if not name.startswith(prefix) or not name.endswith(suffix):
                continue
            try:
                info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            candidates.append((name, info.st_mtime, info.st_size, info.st_dev, info.st_ino))

        candidates.sort(key=lambda row: (row[1], row[0]), reverse=True)
        protected = {row[0] for row in candidates[:keep_latest]}
        expired = [row for row in candidates if row[1] < cutoff and row[0] not in protected]
        removed = []
        skipped_changed = []
        if apply:
            for name, _, _, device, inode in expired:
                try:
                    current_info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                except FileNotFoundError:
                    skipped_changed.append(name)
                    continue
                if (
                    not stat.S_ISREG(current_info.st_mode)
                    or (current_info.st_dev, current_info.st_ino) != (device, inode)
                ):
                    skipped_changed.append(name)
                    continue
                os.unlink(name, dir_fd=root_fd)
                removed.append(name)
            if removed:
                _fsync_directory(root_fd)

        return {
            "directory": str(root),
            "retain_days": retain_days,
            "keep_latest": keep_latest,
            "mode": "APPLY" if apply else "PREVIEW",
            "candidate_count": len(candidates),
            "expired_count": len(expired),
            "removed": removed,
            "skipped_changed": skipped_changed,
            "would_remove": [row[0] for row in expired],
            "status": "RETENTION_APPLIED" if apply else "RETENTION_PREVIEW",
        }
    finally:
        os.close(root_fd)
