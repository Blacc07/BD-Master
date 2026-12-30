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

    external = researched.get("external_corroboration", {})
    external_candidates = external.get("candidates", []) if isinstance(external, dict) else []
    if not isinstance(external_candidates, list):
        external_candidates = []
    external_observations = []
    for signal in external_candidates:
        if not isinstance(signal, dict):
            continue
        source_url = _safe_url(signal.get("source_url"))
        if source_url is None:
            continue
        external_observations.append({
            "source_provider": signal.get("source_name") or "configured_publication_feed",
            "category": "EXTERNAL_PUBLICATION_SIGNAL",
            "metric": "candidate_corroboration",
            "value": {
                "title": signal.get("title"),
                "summary": signal.get("summary"),
                "matched_claims": signal.get("matched_claims", []),
                "status": signal.get("status", "UNREVIEWED"),
            },
            "unit": None,
            "measurement_period": None,
            "network": chain,
            "token_identifier": address,
            "venue": None,
            "publisher": signal.get("publisher"),
            "published_at": signal.get("published_at"),
            "retrieved_at": signal.get("observed_at"),
            "source_url": source_url,
            "review_status": "UNREVIEWED_EXTERNAL_CORROBORATION_CANDIDATE",
            "qualification_usable": False,
            "qualification_effect": "NONE",
        })
    observations.extend(external_observations)

    commercial_claims = first_party.get("commercial_claim_reviews", [])
    if not isinstance(commercial_claims, list):
        commercial_claims = []
    for review in commercial_claims:
        if not isinstance(review, dict):
            continue
        claims = review.get("claims")
        if not isinstance(claims, list):
            continue
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            observations.append({
                "source_provider": "candidate_first_party_website",
                "category": "FIRST_PARTY_COMMERCIAL_DISCLOSURE",
                "metric": claim.get("claim"),
                "value": claim.get("excerpt") or claim.get("matched_phrase"),
                "unit": None,
                "measurement_period": None,
                "network": chain,
                "token_identifier": address,
                "venue": None,
                "service_pipeline": review.get("pipeline"),
                "retrieved_at": review.get("retrieved_at"),
                "source_url": _safe_url(review.get("source_url")),
                "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE",
                "independent_corroboration": False,
                "qualification_effect": "NONE",
            })

    missing = list(researched.get("commercial_qualification", {}).get("missing_requirements", []))
    contact_routes = first_party.get("service_aligned_public_contacts", {})
    if not isinstance(contact_routes, dict):
        contact_routes = {}
    claim_counts = {
        pipeline: sum(
            1 for item in commercial_claims
            if isinstance(item, dict) and item.get("pipeline") == pipeline
        )
        for pipeline in ("market_making_hft", "crypto_payments")
    }
    # Accept the canonical HFT key and the legacy short alias so dossiers
    # consume the actual output of the research stage without losing compatibility.
    hft_contacts = contact_routes.get(
        "hft_market_making", contact_routes.get("hft", [])
    )
    payment_contacts = contact_routes.get("crypto_payment_infrastructure", [])
    def has_high_role_match(items: Any) -> bool:
        return isinstance(items, list) and any(
            isinstance(item, dict) and item.get("service_role_alignment") == "HIGH"
            for item in items
        )

    checks = {
        "exact_token_identity": bool(chain and address),
        "official_project_identity": identity.get("status") == "IDENTITY_CANDIDATE_FOUND",
        "issuer_ownership": identity.get("token_issuer_ownership") == "VERIFIED",
        "dex_market_observations": bool(market.get("pairs")),
        # First-party disclosures are never independent buying signals.
        "independent_buying_signal": False,
        "commercial_capacity": False,
        "public_decision_maker": bool(first_party.get("decision_maker_candidates")),
        "service_aligned_hft_contact": has_high_role_match(hft_contacts),
        "service_aligned_payment_contact": has_high_role_match(payment_contacts),
        "independent_corroboration": False,
    }
    service_opportunity_reviews = {
        "market_making_hft": {
            "first_party_claim_count": claim_counts["market_making_hft"],
            "high_alignment_public_contact": checks["service_aligned_hft_contact"],
            "issuer_ownership_verified": checks["issuer_ownership"],
            "independent_buying_signal_verified": False,
            "commercial_capacity_verified": False,
            "independent_corroboration_verified": False,
            "status": "RESEARCH_ONLY_REVIEW_REQUIRED",
        },
        "crypto_payments": {
            "first_party_claim_count": claim_counts["crypto_payments"],
            "high_alignment_public_contact": checks["service_aligned_payment_contact"],
            "operational_payment_activity_verified": False,
            "independent_buying_signal_verified": False,
            "commercial_capacity_verified": False,
            "independent_corroboration_verified": False,
            "status": "RESEARCH_ONLY_REVIEW_REQUIRED",
        },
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
        "commercial_claim_reviews": commercial_claims,
        "external_corroboration_candidates": external_candidates,
        "external_corroboration_candidate_count": len(external_observations),
        "commercial_claim_review_counts_by_pipeline": claim_counts,
        "service_aligned_public_contacts": contact_routes,
        "evidence_observations": observations,
        "reviewer_next_steps": [
            "Independently verify the issuer owns or controls this exact token contract.",
            "Review first-party commercial claims; do not treat them as independent buying signals.",
            "Review external publication candidates for exact company attribution, publisher ownership, syndication and source independence.",
            "Corroborate market activity and commercial need using independent, attributable sources.",
            "Verify commercial capacity using fresh evidence.",
            "Review the service-aligned public contact and verify current role and authority.",
        ],
        "evidence_checks": checks,
        "service_opportunity_reviews": service_opportunity_reviews,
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
