import hashlib
import json

import pytest

from bd_master.exports.report_manifest import (
    REPORT_FILES, build_report_manifest, verify_report_manifest, write_report_manifest,
)


def _reports(directory):
    for name in REPORT_FILES:
        (directory / name).write_text(f"report:{name}\n", encoding="utf-8")


def test_report_manifest_binds_every_report_hash_size_and_run_identity(tmp_path):
    assert {"company-domain-prospect-report.json", "company-telegram-delivery-report.json"} <= set(REPORT_FILES)
    _reports(tmp_path)
    environment = {
        "GITHUB_REPOSITORY": "Blacc07/BD-Master",
        "GITHUB_SHA": "abc123",
        "GITHUB_RUN_ID": "1234",
        "GITHUB_RUN_ATTEMPT": "2",
    }

    path = write_report_manifest(tmp_path, environment)
    manifest = json.loads(path.read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == 1
    assert manifest["repository"] == environment["GITHUB_REPOSITORY"]
    assert manifest["commit_sha"] == environment["GITHUB_SHA"]
    assert manifest["workflow_run_id"] == environment["GITHUB_RUN_ID"]
    assert manifest["workflow_run_attempt"] == environment["GITHUB_RUN_ATTEMPT"]
    assert {item["path"] for item in manifest["files"]} == set(REPORT_FILES)
    for item in manifest["files"]:
        content = (tmp_path / item["path"]).read_bytes()
        assert item["size_bytes"] == len(content)
        assert item["sha256"] == hashlib.sha256(content).hexdigest()
    assert path.stat().st_mode & 0o777 == 0o600


def test_report_manifest_fails_closed_for_missing_or_empty_reports(tmp_path):
    _reports(tmp_path)
    (tmp_path / REPORT_FILES[0]).unlink()
    with pytest.raises(ValueError, match="regular file"):
        build_report_manifest(tmp_path)

    (tmp_path / REPORT_FILES[0]).write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="must not be empty"):
        build_report_manifest(tmp_path)


def test_report_manifest_rejects_symlinked_report_and_output(tmp_path):
    outside = tmp_path.parent / "outside-report.txt"
    outside.write_text("private", encoding="utf-8")
    for name in REPORT_FILES:
        (tmp_path / name).write_text("valid", encoding="utf-8")
    (tmp_path / REPORT_FILES[0]).unlink()
    (tmp_path / REPORT_FILES[0]).symlink_to(outside)
    with pytest.raises(ValueError, match="regular file"):
        build_report_manifest(tmp_path)

    (tmp_path / REPORT_FILES[0]).unlink()
    (tmp_path / REPORT_FILES[0]).write_text("valid", encoding="utf-8")
    (tmp_path / "report-manifest.json").symlink_to(outside)
    with pytest.raises(ValueError, match="must not be a symlink"):
        write_report_manifest(tmp_path)



def test_report_manifest_verifier_accepts_intact_bundle_and_rejects_tampering(tmp_path):
    _reports(tmp_path)
    write_report_manifest(tmp_path)
    manifest = verify_report_manifest(tmp_path)
    assert manifest["manifest_version"] == 1

    (tmp_path / REPORT_FILES[1]).write_text("tampered prospect data", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity verification failed"):
        verify_report_manifest(tmp_path)


def test_report_manifest_verifier_rejects_duplicate_missing_and_symlink_entries(tmp_path):
    _reports(tmp_path)
    write_report_manifest(tmp_path)
    manifest_path = tmp_path / "report-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"].append(dict(manifest["files"][0]))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="each required report exactly once"):
        verify_report_manifest(tmp_path)

    manifest["files"].pop()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    outside = tmp_path.parent / "outside-lead-report.csv"
    outside.write_text("sensitive", encoding="utf-8")
    target = tmp_path / REPORT_FILES[1]
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(ValueError, match="regular file"):
        verify_report_manifest(tmp_path)
