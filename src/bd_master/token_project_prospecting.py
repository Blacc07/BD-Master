"""Token-led project weakness research without legal-entity identity gating."""
from __future__ import annotations

from datetime import datetime, timezone

from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.research.first_party import inspect_first_party_page
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.research.liquidity_need import detect_liquidity_need_candidate
from bd_master.research.market_gap_signals import detect_market_gap_signals


def _project_name(candidate: dict) -> str:
    for key in ("project_name", "token_name", "name", "token_symbol", "symbol"):
        value = candidate.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:160]
    return "Unknown token project"


def _project_url(candidate: dict) -> str | None:
    for key in ("project_url", "official_website", "website", "url"):
        value = candidate.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _service_opportunities(market_gap: dict, payment: dict) -> list[dict]:
    opportunities = []
    for signal in market_gap.get("signals", []):
        if not isinstance(signal, dict):
            continue
        code = signal.get("code")
        if code == "CEX_WIDE_SPREAD_OR_THIN_DEPTH":
            service = "HFT_AND_MARKET_MAKING"
        elif code in {
            "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
            "LIMITED_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
            "HIGH_VOLUME_TO_POOL_LIQUIDITY",
            "HIGH_DEX_VOLUME_TO_LIQUIDITY",
        }:
            service = "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT"
        else:
            continue
        opportunities.append({
            "service": service, "signal_code": code,
            "severity": signal.get("severity"),
            "evidence": signal.get("interpretation"),
            "observed_value": signal.get("observed_value"),
            "threshold": signal.get("threshold"),
            "evidence_scope": signal.get("evidence_scope"),
            "source_type": "MARKET_DATA", "human_review_required": True,
        })
    if payment.get("potential_crypto_payment_integration_fit") is True:
        opportunities.append({
            "service": "CRYPTO_PAYMENT_INTEGRATION",
            "signal_code": "PAYMENT_PLATFORM_WITH_MERCHANT_ACTIVITY_CRYPTO_SUPPORT_NOT_OBSERVED",
            "severity": "REVIEW",
            "evidence": (
                "The reviewed first-party page describes payment-platform/checkout and "
                "merchant/B2B activity, but crypto-payment support was not observed on that "
                "page. This is a research hypothesis, not proof that support is absent."
            ),
            "source_type": "FIRST_PARTY_PRODUCT_ACTIVITY",
            "human_review_required": True,
        })
    return opportunities


def research_token_project_prospects(
    candidates: list[dict], *, max_candidates: int = 20, max_contact_pages: int = 3,
) -> dict:
    """Research discovered token projects and return evidence-backed review candidates."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 100:
        raise ValueError("max_candidates must be between 1 and 100")
    if isinstance(max_contact_pages, bool) or not isinstance(max_contact_pages, int) or not 1 <= max_contact_pages <= 5:
        raise ValueError("max_contact_pages must be between 1 and 5")

    projects, errors = [], []
    for candidate in candidates[:max_candidates]:
        if not isinstance(candidate, dict):
            continue
        name, website = _project_name(candidate), _project_url(candidate)
        if not website:
            errors.append({"token_symbol": candidate.get("token_symbol"),
                           "stage": "PROJECT_WEBSITE", "error_type": "MissingProjectWebsite"})
            continue
        try:
            market_gap = detect_market_gap_signals(candidate, observed_at=candidate.get("observed_at"))
            page = inspect_first_party_page(website, website, purpose="company")
            observation = {
                "purpose": "company", "source_url": page["source_url"],
                "page_title": page.get("page_title") or name,
                "extracted_text": page.get("text", ""),
                "retrieved_at": page["retrieved_at"],
                "status": "UNREVIEWED", "qualification_effect": "NONE",
            }
            liquidity = detect_liquidity_need_candidate(observation, official_website=website)
            hft = assess_hft_first_party_observation(observation, official_website=website)
            payment = assess_crypto_payment_first_party_observation(observation, official_website=website)
            opportunities = _service_opportunities(market_gap, payment)
            contacts = discover_company_contact_channels(
                official_website=website, company_name=name, max_pages=max_contact_pages,
            ) if opportunities else {"candidate_count": 0, "candidates": [], "pages_inspected": 0, "errors": []}
            projects.append({
                "project_name": name, "token_symbol": candidate.get("token_symbol"),
                "chain_id": candidate.get("chain_id"), "token_address": candidate.get("token_address"),
                "official_website": website, "market_source_urls": candidate.get("source_urls", []),
                "market_observations": candidate.get("market_observations", {}),
                "market_observed_at": candidate.get("observed_at"),
                "first_party_research": {
                    "source_url": page["source_url"], "page_title": page.get("page_title", ""),
                    "retrieved_at": page["retrieved_at"], "liquidity_activity": liquidity,
                    "hft_activity": hft, "crypto_payment_activity": payment,
                },
                "market_gap_assessment": market_gap, "service_opportunities": opportunities,
                "public_contacts": contacts.get("candidates", []),
                "contact_research": {
                    "candidate_count": contacts.get("candidate_count", 0),
                    "pages_inspected": contacts.get("pages_inspected", 0),
                    "errors": contacts.get("errors", []),
                },
                "prospect_status": "REVIEWABLE_PROSPECT" if opportunities else "NO_SERVICE_RELEVANT_WEAKNESS_FOUND",
                "review_status": "UNREVIEWED", "qualification_usable": False,
                "qualification_effect": "NONE", "outreach_sent": False,
                "limitations": [
                    "Legal-entity identity and company registration are not required.",
                    "Market metrics are source-attributed observations, not proof of executable depth or persistent weakness.",
                    "A website phrase or unobserved feature is not proof of a weakness; human review is required.",
                    "Crypto payment fit requires explicit payment-platform and merchant/B2B activity; unobserved support is not proof of absence.",
                    "Contacts are retained only when explicitly published or linked from the official project website.",
                    "No qualification decision or prospect outreach is performed.",
                ],
            })
        except Exception as exc:
            errors.append({"token_symbol": candidate.get("token_symbol"),
                           "stage": "TOKEN_PROJECT_RESEARCH", "error_type": type(exc).__name__})

    prospects = [item for item in projects if item["prospect_status"] == "REVIEWABLE_PROSPECT"]
    return {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "candidate_count": min(len(candidates), max_candidates),
        "projects_researched": len(projects), "prospect_count": len(prospects),
        "projects": projects, "prospects": prospects, "errors": errors,
        "safety": {
            "legal_entity_identity_required": False, "company_records_created": 0,
            "token_to_company_attribution_required": False, "qualification_usable": False,
            "outreach_sent": False, "paid_services_required": False,
        },
    }
