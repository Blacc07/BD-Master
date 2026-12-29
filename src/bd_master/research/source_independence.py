"""Conservative publisher/source independence assessment.

A different hostname is not proof of an independent publisher. This module
identifies obvious same-domain, configured-affiliation, same-publisher and
duplicate-content relationships, and otherwise leaves independence unverified.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode


_TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
_TRACKING_PREFIXES = ("utm_",)


def normalized_host(url: str) -> str:
    parsed = urlparse(url)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError("Source URL must be credential-free standard-port HTTPS")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _normalize_domain_input(value: str) -> str:
    """Accept a hostname or HTTPS URL for configured domain metadata."""
    candidate = value if "://" in value else "https://" + value
    return normalized_host(candidate)


def _same_domain_family(left: str, right: str) -> bool:
    return left == right or left.endswith("." + right) or right.endswith("." + left)


def canonical_source_url(url: str) -> str:
    host = normalized_host(url)
    parsed = urlparse(url)
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/":
        path = path.rstrip("/")
    query = [
        (key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_KEYS
        and not key.lower().startswith(_TRACKING_PREFIXES)
    ]
    return urlunparse(("https", host, path, "", urlencode(sorted(query)), ""))


def content_fingerprint(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Source text is required for content fingerprinting")
    normalized = re.sub(r"\s+", " ", text).strip().casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def assess_source_independence(
    source_url: str,
    official_company_url: str,
    *,
    prior_source_urls: list[str] | None = None,
    known_affiliated_domains: list[str] | None = None,
    source_text: str | None = None,
    prior_content_fingerprints: list[str] | None = None,
) -> dict:
    """Return a cautious relationship label; never assert editorial independence."""
    source_host = normalized_host(source_url)
    official_host = normalized_host(official_company_url)
    affiliation_hosts = {
        _normalize_domain_input(item) for item in (known_affiliated_domains or [])
    }
    prior_hosts = {
        _normalize_domain_input(item) for item in (prior_source_urls or [])
    }
    fingerprint = content_fingerprint(source_text) if source_text is not None else None
    duplicate = bool(
        fingerprint and fingerprint in set(prior_content_fingerprints or [])
    )

    if _same_domain_family(source_host, official_host):
        status = "SAME_COMPANY_DOMAIN"
    elif any(_same_domain_family(source_host, item) for item in affiliation_hosts):
        status = "KNOWN_AFFILIATED_DOMAIN"
    elif any(_same_domain_family(source_host, item) for item in prior_hosts):
        status = "SAME_PUBLISHER_DOMAIN"
    elif duplicate:
        status = "DUPLICATE_CONTENT_ACROSS_DOMAINS"
    else:
        status = "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED"

    return {
        "source_url": canonical_source_url(source_url),
        "source_domain": source_host,
        "official_company_domain": official_host,
        "relationship_status": status,
        "content_fingerprint": fingerprint,
        "independent_publisher_verified": False,
        "qualification_usable": False,
        "limitations": [
            "A different domain is not proof of different ownership or editorial independence.",
            "Configured affiliation data may be incomplete.",
            "Exact duplicate text is a syndication/copy warning; paraphrased copies may not be detected.",
            "No result from this assessment can satisfy a qualification hard gate.",
        ],
    }
