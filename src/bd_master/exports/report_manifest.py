"""Create a private, integrity-verifiable manifest for encrypted lead reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

# Exact review outputs produced by the identity-free daily-discovery workflow.
REPORT_FILES = (
    "token-discovery-run-report.json",
    "telegram-delivery-report.json",
    "company-domain-prospect-report.json",
    "company-telegram-delivery-report.json",
    "multichain-prospect-dossiers.jsonl",
    "multichain-run-report.json",
)


def build_report_manifest(
    directory: Path, environment: Mapping[str, str] | None = None,
) -> dict:
    """Hash each required regular report file and bind it to its CI run."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Report directory must be a real directory, not a symlink")
    files = []
    for name in REPORT_FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Required report must be a regular file: {name}")
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        if size == 0:
            raise ValueError(f"Required report must not be empty: {name}")
        files.append({"path": name, "size_bytes": size, "sha256": digest.hexdigest()})

    env = environment if environment is not None else os.environ
    return {
        "manifest_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repository": env.get("GITHUB_REPOSITORY"),
        "commit_sha": env.get("GITHUB_SHA"),
        "workflow_run_id": env.get("GITHUB_RUN_ID"),
        "workflow_run_attempt": env.get("GITHUB_RUN_ATTEMPT"),
        "files": files,
    }


def verify_report_manifest(directory: Path) -> dict:
    """Verify the manifest's exact allowlist, sizes and SHA-256 digests."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Report directory must be a real directory, not a symlink")
    manifest_path = directory / "report-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("Report manifest must be a regular file")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Report manifest is unreadable or invalid JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("manifest_version") != 1:
        raise ValueError("Unsupported report manifest version")
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise ValueError("Report manifest files must be a list")
    expected = set(REPORT_FILES)
    names = [entry.get("path") for entry in entries if isinstance(entry, dict)]
    if len(names) != len(entries) or len(names) != len(expected) or set(names) != expected:
        raise ValueError("Report manifest must contain each required report exactly once")
    for entry in entries:
        name = entry["path"]
        if not isinstance(entry.get("size_bytes"), int) or entry["size_bytes"] <= 0:
            raise ValueError(f"Invalid size in report manifest: {name}")
        digest_value = entry.get("sha256")
        if not isinstance(digest_value, str) or len(digest_value) != 64:
            raise ValueError(f"Invalid SHA-256 value in report manifest: {name}")
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Manifest report must be a regular file: {name}")
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        if size != entry["size_bytes"] or digest.hexdigest() != digest_value:
            raise ValueError(f"Report integrity verification failed: {name}")
    return manifest


def write_report_manifest(
    directory: Path, environment: Mapping[str, str] | None = None,
) -> Path:
    directory = Path(directory)
    manifest_path = directory / "report-manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Report manifest destination must not be a symlink")
    manifest = build_report_manifest(directory, environment)
    payload = json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, prefix=".report-manifest-",
            suffix=".tmp", delete=False,
        ) as stream:
            temporary_name = stream.name
            os.chmod(temporary_name, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, manifest_path)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data"))
    parser.add_argument("--verify", action="store_true", help="Verify an existing manifest and every report hash")
    args = parser.parse_args()
    try:
        if args.verify:
            verify_report_manifest(args.directory)
            print("Report manifest and all report hashes verified")
        else:
            path = write_report_manifest(args.directory)
            print(f"Created encrypted-bundle manifest: {path.name}")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"report manifest failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
