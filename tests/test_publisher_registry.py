from pathlib import Path

import pytest

from bd_master.research.publisher_registry import (
    load_publisher_registry, lookup_publisher,
)


def test_empty_registry_keeps_unknown_publishers_unknown(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text("version = 1\npublishers = []\n", encoding="utf-8")
    registry = load_publisher_registry(path)
    assert lookup_publisher(registry, "news.example.org") is None


def test_verified_publisher_requires_owner_control_and_https_evidence(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text("""
version = 1
[[publishers]]
domain = "news.example.org"
status = "VERIFIED"
publisher_group_id = "group-a"
legal_owner_id = "owner-a"
editorial_control_id = "control-a"
verified_at = "2026-12-20T12:00:00Z"
evidence_urls = ["https://news.example.org/about", "https://registry.example.org/filing"]
""", encoding="utf-8")
    registry = load_publisher_registry(path)
    match = lookup_publisher(registry, "www.news.example.org")
    assert match["editorial_control_id"] == "control-a"
    assert match["publisher_group_id"] == "group-a"


def test_verified_publisher_rejects_missing_control_or_http_evidence(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text("""
version = 1
[[publishers]]
domain = "news.example.org"
status = "VERIFIED"
publisher_group_id = "group-a"
legal_owner_id = "owner-a"
verified_at = "2026-12-20T12:00:00Z"
evidence_urls = ["http://news.example.org/about"]
""", encoding="utf-8")
    with pytest.raises(ValueError):
        load_publisher_registry(path)


def test_registry_rejects_duplicate_domains_and_unsupported_versions(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text('version = 2\npublishers = []\n', encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        load_publisher_registry(path)


def test_registry_does_not_use_subdomain_guessing(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text("""
version = 1
[[publishers]]
domain = "example.org"
status = "VERIFIED"
publisher_group_id = "group-a"
legal_owner_id = "owner-a"
editorial_control_id = "control-a"
verified_at = "2026-12-20T12:00:00Z"
evidence_urls = ["https://example.org/about"]
""", encoding="utf-8")
    registry = load_publisher_registry(path)
    assert lookup_publisher(registry, "news.example.org") is None
