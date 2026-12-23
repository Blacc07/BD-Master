"""Validate first-party wallet and crypto-payment disclosure evidence.

A disclosure is an attribution lead, not cryptographic proof of control or proof
that observed transfers are customer payments. This module deliberately emits
candidate evidence only; it cannot qualify a company or populate payment metrics.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse


_EVM_ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
_CHAIN_ID = re.compile(r"^[1-9][0-9]{0,8}$")
_CRYPTO_TERMS = ("crypto", "stablecoin", "usdc", "usdt", "bitcoin", "ethereum", "digital asset")
_PAYMENT_TERMS = ("payment", "payments", "merchant", "checkout", "invoice", "pay")
_ACCEPTANCE_TERMS = ("accept", "accepted", "receive", "receiving", "settle", "settlement")


class FirstPartyEvidenceError(ValueError):
    """First-party evidence is missing, malformed, or not from the official site."""


def _official_host(official_site_url: str) -> str:
    parsed = urlparse(official_site_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise FirstPartyEvidenceError("Official company website must be a credential-free HTTPS URL")
    return parsed.hostname.rstrip(".").lower()


def _validate_official_page(official_site_url: str, source_page_url: str) -> str:
    official_host = _official_host(official_site_url)
    source = urlparse(source_page_url)
    if source.scheme != "https" or not source.hostname or source.username or source.password:
        raise FirstPartyEvidenceError("Evidence page must be a credential-free HTTPS URL")
    source_host = source.hostname.rstrip(".").lower()
    if source_host != official_host and not source_host.endswith("." + official_host):
        raise FirstPartyEvidenceError("Evidence page is not hosted on the supplied official company domain")
    return source_host


def _validate_timestamp(observed_at: str) -> str:
    if not isinstance(observed_at, str) or not observed_at:
        raise FirstPartyEvidenceError("observed_at must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FirstPartyEvidenceError("observed_at must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FirstPartyEvidenceError("observed_at must include a timezone")
    return parsed.isoformat()


def _validate_excerpt(excerpt: str, page_title: str) -> None:
    if not isinstance(page_title, str) or not page_title.strip():
        raise FirstPartyEvidenceError("source page title is required")
    if not isinstance(excerpt, str) or len(excerpt.strip()) < 20:
        raise FirstPartyEvidenceError("A meaningful source excerpt is required")
    if len(excerpt) > 4000:
        raise FirstPartyEvidenceError("Source excerpt exceeds the 4,000 character limit")


def record_wallet_disclosure(
    *,
    company_name: str,
    official_site_url: str,
    source_page_url: str,
    source_page_title: str,
    excerpt: str,
    observed_at: str,
    chain_id: str,
    wallet_address: str,
) -> dict:
    """Record an exact wallet disclosure on the supplied official domain."""
    if not isinstance(company_name, str) or not company_name.strip():
        raise FirstPartyEvidenceError("company_name is required")
    _validate_official_page(official_site_url, source_page_url)
    _validate_excerpt(excerpt, source_page_title)
    timestamp = _validate_timestamp(observed_at)
    if not isinstance(chain_id, str) or not _CHAIN_ID.fullmatch(chain_id):
        raise FirstPartyEvidenceError("chain_id must be an exact positive numeric EVM chain ID")
    if not isinstance(wallet_address, str) or not _EVM_ADDRESS.fullmatch(wallet_address):
        raise FirstPartyEvidenceError("wallet_address must be an exact 20-byte EVM address")
    if wallet_address.lower() not in excerpt.lower():
        raise FirstPartyEvidenceError("Source excerpt must contain the exact wallet address")

    return {
        "evidence_type": "FIRST_PARTY_WALLET_DISCLOSURE",
        "company_name": company_name.strip(),
        "official_site_url": official_site_url,
        "source_page_url": source_page_url,
        "source_page_title": source_page_title.strip(),
        "excerpt": excerpt.strip(),
        "observed_at": timestamp,
        "chain_id": chain_id,
        "wallet_address": wallet_address.lower(),
        "attribution_status": "FIRST_PARTY_DISCLOSURE_CANDIDATE",
        "ownership_cryptographically_verified": False,
        "payment_activity_proven": False,
        "qualification_usable": False,
        "interpretation": (
            "The supplied excerpt on the supplied official company domain explicitly "
            "mentions this wallet. This is first-party disclosure evidence, not proof "
            "of exclusive wallet control, beneficial ownership, or payment activity."
        ),
    }


def record_payment_use_disclosure(
    *,
    company_name: str,
    official_site_url: str,
    source_page_url: str,
    source_page_title: str,
    excerpt: str,
    observed_at: str,
) -> dict:
    """Record a candidate first-party disclosure of crypto payment functionality."""
    if not isinstance(company_name, str) or not company_name.strip():
        raise FirstPartyEvidenceError("company_name is required")
    _validate_official_page(official_site_url, source_page_url)
    _validate_excerpt(excerpt, source_page_title)
    timestamp = _validate_timestamp(observed_at)
    normalized = excerpt.casefold()
    has_crypto = any(term in normalized for term in _CRYPTO_TERMS)
    has_payment = any(term in normalized for term in _PAYMENT_TERMS)
    has_acceptance = any(term in normalized for term in _ACCEPTANCE_TERMS)
    if not (has_crypto and has_payment and has_acceptance):
        raise FirstPartyEvidenceError(
            "Excerpt must explicitly connect crypto/stablecoins with payment acceptance or settlement"
        )
    return {
        "evidence_type": "FIRST_PARTY_CRYPTO_PAYMENT_DISCLOSURE",
        "company_name": company_name.strip(),
        "official_site_url": official_site_url,
        "source_page_url": source_page_url,
        "source_page_title": source_page_title.strip(),
        "excerpt": excerpt.strip(),
        "observed_at": timestamp,
        "disclosure_status": "FIRST_PARTY_PAYMENT_CLAIM_CANDIDATE",
        "wallet_linked": False,
        "actual_transactions_verified": False,
        "merchant_adoption_proven": False,
        "qualification_usable": False,
        "interpretation": (
            "The official-domain excerpt appears to describe crypto-payment acceptance "
            "or settlement. It does not prove the feature is currently operational, "
            "used by customers, linked to a particular wallet, or generating payments."
        ),
    }
