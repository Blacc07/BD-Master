from pathlib import Path

import pytest

from bd_master.research.publisher_registry import (
    compare_publishers, load_publisher_registry, lookup_publisher,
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



def _relationship_registry():
    return {
        "version": 1,
        "publishers": {
            "alpha.example.net": {
                "domain": "alpha.example.net", "status": "VERIFIED",
                "publisher_group_id": "group-shared",
                "legal_owner_id": "owner-shared",
                "editorial_control_id": "control-alpha",
                "syndication_group_ids": ["wire-network"],
                "evidence_urls": ["https://alpha.example.net/about"],
                "syndication_evidence_urls": ["https://alpha.example.net/syndication"],
                "verified_at": "2026-12-20T12:00:00Z",
            },
            "beta.example.org": {
                "domain": "beta.example.org", "status": "VERIFIED",
                "publisher_group_id": "group-shared",
                "legal_owner_id": "owner-shared",
                "editorial_control_id": "control-beta",
                "syndication_group_ids": ["wire-network"],
                "evidence_urls": ["https://beta.example.org/about"],
                "syndication_evidence_urls": ["https://beta.example.org/partners"],
                "verified_at": "2026-12-21T12:00:00Z",
            },
        },
    }


def test_compare_publishers_reports_shared_owner_group_control_and_syndication():
    result = compare_publishers(
        _relationship_registry(), "alpha.example.net", "beta.example.org",
    )
    types = {item["type"] for item in result["shared_relationships"]}
    assert types == {
        "SAME_PUBLISHER_GROUP", "SHARED_LEGAL_OWNER",
        "SHARED_SYNDICATION_NETWORK",
    }
    assert result["relationship_status"] == "SHARED_PUBLISHER_RELATIONSHIP"
    assert "https://alpha.example.net/syndication" in result["evidence_urls"]
    assert result["independence_verified"] is False
    assert result["may_approve_corroboration"] is False
    assert result["qualification_usable"] is False


def test_distinct_registry_ids_do_not_prove_editorial_independence():
    registry = _relationship_registry()
    registry["publishers"]["beta.example.org"]["publisher_group_id"] = "group-beta"
    registry["publishers"]["beta.example.org"]["legal_owner_id"] = "owner-beta"
    registry["publishers"]["beta.example.org"]["syndication_group_ids"] = []
    result = compare_publishers(registry, "alpha.example.net", "beta.example.org")
    assert result["relationship_status"] == "NO_SHARED_RELATIONSHIP_RECORDED_INDEPENDENCE_UNPROVEN"
    assert result["shared_relationships"] == []
    assert result["independence_verified"] is False


def test_compare_publishers_with_unknown_domain_fails_closed():
    result = compare_publishers(
        _relationship_registry(), "alpha.example.net", "unknown.example.com",
    )
    assert result["relationship_status"] == "UNVERIFIED_PUBLISHER"
    assert result["shared_relationships"] == []
    assert result["may_approve_corroboration"] is False


def test_registry_requires_evidence_for_declared_syndication_group(tmp_path):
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
evidence_urls = ["https://news.example.org/about"]
syndication_group_ids = ["wire-a"]
""", encoding="utf-8")
    with pytest.raises(ValueError, match="evidence_urls"):
        load_publisher_registry(path)
