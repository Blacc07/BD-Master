"""Build source-attributed, review-ready prospect dossiers from research queue records.

A dossier is a research artifact, not an approved lead or qualification decision.
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse
from typing import Any


def _safe_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value


def _observation(source: str, category: str, value: Any, unit: str | None = None) -> dict:
    return {
        "source_provider": source,
        "category": category,
        "value": value,
        "unit": unit,
        "retrieved_at": None,
        "source_url": None,
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }


def build_prospect_dossier(researched: dict) -> dict:
    """Create a reproducible research packet while preserving unknowns and caveats."""
    if not isinstance(researched, dict):
        raise ValueError("researched candidate must be an object")
    candidate = researched.get("candidate")
    market = researched.get("market_research")
    summary = researched.get("market_summary")
    identity = researched.get("identity_research")
    first_party = researched.get("first_party_research")
    if not all(isinstance(item, dict) for item in (candidate, market, summary, identity, first_party)):
        raise ValueError("research record is missing required structured sections")

    chain = candidate.get("chain_id")
    address = candidate.get("token_address")
    if not isinstance(chain, str) or not chain or not isinstance(address, str) or not address:
        raise ValueError("candidate must include an exact chain identifier and token address")

    observations = []
    for pair in market.get("pairs", []) if isinstance(market.get("pairs"), list) else []:
        if not isinstance(pair, dict):
            continue
        for metric, unit in (("volume_24h_usd", "USD/24h"), ("liquidity_usd", "USD")):
            value = pair.get(metric)
            observations.append({
                "source_provider": market.get("source_name") or "unknown",
                "category": "DEX_MARKET",
                "metric": metric,
                "value": value if isinstance(value, (int, float)) and not isinstance(value, bool) else None,
                "unit": unit,
                "measurement_period": "24h" if metric == "volume_24h_usd" else "point_in_time",
                "network": chain,
                "token_identifier": address,
                "venue": pair.get("dex_id"),
                "retrieved_at": market.get("retrieved_at"),
                "source_url": _safe_url(pair.get("url")),
                "review_status": "UNREVIEWED",
                "qualification_effect": "NONE",
            })

    for page in first_party.get("observations", []) if isinstance(first_party.get("observations"), list) else []:
        if not isinstance(page, dict):
            continue
        observations.append({
            "source_provider": "candidate_first_party_website",
            "category": page.get("page_category") or "FIRST_PARTY",
            "metric": "published_page_content",
            "value": page.get("text_excerpt"),
            "unit": None,
            "measurement_period": None,
            "network": chain,
            "token_identifier": address,
            "venue": None,
            "retrieved_at": page.get("retrieved_at"),
            "source_url": _safe_url(page.get("source_url")),
            "review_status": "UNREVIEWED",
            "qualification_effect": "NONE",
        })

    missing = list(researched.get("commercial_qualification", {}).get("missing_requirements", []))
    checks = {
        "exact_token_identity": bool(chain and address),
        "official_project_identity": identity.get("status") == "IDENTITY_CANDIDATE_FOUND",
        "issuer_ownership": identity.get("token_issuer_ownership") == "VERIFIED",
        "dex_market_observations": bool(market.get("pairs")),
        "independent_buying_signal": False,
        "commercial_capacity": False,
        "public_decision_maker": bool(first_party.get("decision_maker_candidates")),
        "independent_corroboration": False,
    }
    return {
        "record_type": "BD_MASTER_PROSPECT_RESEARCH_DOSSIER",
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "candidate": {
            "name": candidate.get("name"),
            "symbol": candidate.get("symbol"),
            "network": chain,
            "token_address": address,
        },
        "market_summary": summary,
        "identity_status": identity.get("status", "UNVERIFIED"),
        "issuer_ownership_status": identity.get("token_issuer_ownership", "UNVERIFIED"),
        "commercial_claim_reviews": first_party.get("commercial_claim_reviews", []),
        "service_aligned_public_contacts": first_party.get("service_aligned_public_contacts", {}),
        "evidence_observations": observations,
        "evidence_checks": checks,
        "missing_requirements": missing,
        "lead_status": "RESEARCH_ONLY_REVIEW_REQUIRED",
        "qualification_usable": False,
        "submission_created": False,
        "outreach_performed": False,
        "data_policy": {
            "unknown_metrics_are_null": True,
            "first_party_claims_are_not_independent": True,
            "pool_metrics_are_not_summed": True,
            "no_automatic_qualification": True,
            "paid_enrichment_used": False,
        },
    }
