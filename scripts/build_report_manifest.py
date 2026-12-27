#!/usr/bin/env python3
"""Create a private, reproducible-integrity manifest for the encrypted run reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

REPORT_FILES = (
    "portfolio-readiness.json",
    "service-prospects.csv",
    "service-prospects-run-report.json",
    "autonomous-run-report.json",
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


def write_report_manifest(directory: Path, environment: Mapping[str, str] | None = None) -> Path:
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
    args = parser.parse_args()
    try:
        path = write_report_manifest(args.directory)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"report manifest failed: {exc}\n")
    print(f"Created encrypted-bundle manifest: {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
