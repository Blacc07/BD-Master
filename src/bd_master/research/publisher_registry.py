"""Curated publisher ownership/editorial-control registry.

Entries are human-maintained assertions with explicit source URLs and a
verification timestamp. Registry membership annotates provenance only; it
never approves an article or creates qualification evidence.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import tomllib
from urllib.parse import urlparse


REGISTRY_VERSION = 1
_ALLOWED_STATUSES = {"VERIFIED", "UNVERIFIED", "REVOKED"}


def _domain(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Publisher domain is required")
    parsed = urlparse("https://" + value.strip().lower().rstrip("."))
    if parsed.hostname != value.strip().lower().rstrip(".") or not parsed.hostname:
        raise ValueError("Publisher domain must be a bare hostname")
    host = parsed.hostname.removeprefix("www.")
    if "." not in host or re.search(r"[^a-z0-9.-]", host):
        raise ValueError("Publisher domain must be a valid public hostname")
    return host


def _https_evidence(values: object) -> list[str]:
    if not isinstance(values, list) or not values:
        raise ValueError("Verified publisher entries require evidence_urls")
    result = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Publisher evidence URLs must be strings")
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Publisher evidence URLs must be credential-free HTTPS URLs")
        result.append(value)
    return result


def load_publisher_registry(path: str | Path) -> dict:
    """Load and validate a versioned TOML registry; unknown domains stay unknown."""
    with Path(path).open("rb") as handle:
        raw = tomllib.load(handle)
    if raw.get("version") != REGISTRY_VERSION:
        raise ValueError("Unsupported publisher registry version")
    entries = raw.get("publishers", [])
    if not isinstance(entries, list):
        raise ValueError("publishers must be an array of tables")
    by_domain = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Publisher entries must be tables")
        domain = _domain(entry.get("domain"))
        status = entry.get("status", "UNVERIFIED")
        if status not in _ALLOWED_STATUSES:
            raise ValueError("Unsupported publisher registry status")
        normalized = dict(entry)
        normalized["domain"] = domain
        normalized["status"] = status
        if status == "VERIFIED":
            for key in ("publisher_group_id", "legal_owner_id", "editorial_control_id"):
                if not isinstance(entry.get(key), str) or not entry[key].strip():
                    raise ValueError(f"Verified publisher entries require {key}")
            normalized["evidence_urls"] = _https_evidence(entry.get("evidence_urls"))
            verified_at = entry.get("verified_at")
            if not isinstance(verified_at, str):
                raise ValueError("Verified publisher entries require verified_at")
            try:
                parsed = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("verified_at must be timezone-aware ISO-8601") from exc
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("verified_at must be timezone-aware ISO-8601")
        if domain in by_domain:
            raise ValueError("Duplicate publisher domain in registry")
        by_domain[domain] = normalized
    return {"version": REGISTRY_VERSION, "publishers": by_domain}


def load_default_publisher_registry() -> dict:
    root = Path(__file__).resolve().parents[3]
    path = root / "config" / "publisher_registry.toml"
    if not path.exists():
        return {"version": REGISTRY_VERSION, "publishers": {}}
    return load_publisher_registry(path)


def lookup_publisher(registry: dict, domain: str | None) -> dict | None:
    """Return a copy of a verified entry; never infer from suffix similarity."""
    if not isinstance(registry, dict) or not isinstance(registry.get("publishers"), dict):
        raise ValueError("Validated publisher registry is required")
    if not isinstance(domain, str) or not domain.strip():
        return None
    try:
        key = _domain(domain)
    except ValueError:
        return None
    entry = registry["publishers"].get(key)
    if not entry or entry.get("status") != "VERIFIED":
        return None
    return dict(entry)
