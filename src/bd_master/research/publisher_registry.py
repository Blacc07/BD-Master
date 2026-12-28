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
            syndication_groups = entry.get("syndication_group_ids", [])
            if not isinstance(syndication_groups, list) or any(
                not isinstance(value, str) or not value.strip()
                for value in syndication_groups
            ):
                raise ValueError("syndication_group_ids must be a list of non-empty strings")
            normalized["syndication_group_ids"] = sorted(set(syndication_groups))
            if normalized["syndication_group_ids"]:
                normalized["syndication_evidence_urls"] = _https_evidence(
                    entry.get("syndication_evidence_urls")
                )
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



def compare_publishers(registry: dict, first_domain: str, second_domain: str) -> dict:
    """Compare only explicit, verified registry relationships between two domains.

    Different recorded IDs are not proof of editorial independence. This
    function is descriptive metadata and never approves corroboration.
    """
    first = lookup_publisher(registry, first_domain)
    second = lookup_publisher(registry, second_domain)
    base = {
        "first_domain": first_domain,
        "second_domain": second_domain,
        "independence_verified": False,
        "may_approve_corroboration": False,
        "qualification_usable": False,
    }
    if first is None or second is None:
        return {
            **base,
            "relationship_status": "UNVERIFIED_PUBLISHER",
            "shared_relationships": [],
            "evidence_urls": [],
        }

    relationships = []
    for field, relationship_type in (
        ("publisher_group_id", "SAME_PUBLISHER_GROUP"),
        ("legal_owner_id", "SHARED_LEGAL_OWNER"),
        ("editorial_control_id", "SHARED_EDITORIAL_CONTROL"),
    ):
        if first.get(field) == second.get(field):
            relationships.append({
                "type": relationship_type,
                "identifier": first[field],
            })

    first_syndication = set(first.get("syndication_group_ids", []))
    second_syndication = set(second.get("syndication_group_ids", []))
    for identifier in sorted(first_syndication & second_syndication):
        relationships.append({
            "type": "SHARED_SYNDICATION_NETWORK",
            "identifier": identifier,
        })

    evidence_urls = sorted(set(first.get("evidence_urls", [])) | set(second.get("evidence_urls", [])))
    if any(item["type"] == "SHARED_SYNDICATION_NETWORK" for item in relationships):
        evidence_urls = sorted(
            set(evidence_urls)
            | set(first.get("syndication_evidence_urls", []))
            | set(second.get("syndication_evidence_urls", []))
        )

    return {
        **base,
        "relationship_status": (
            "SHARED_PUBLISHER_RELATIONSHIP" if relationships
            else "NO_SHARED_RELATIONSHIP_RECORDED_INDEPENDENCE_UNPROVEN"
        ),
        "shared_relationships": relationships,
        "evidence_urls": evidence_urls,
        "publisher_registry_verified_at": {
            first_domain: first.get("verified_at"),
            second_domain: second.get("verified_at"),
        },
    }
