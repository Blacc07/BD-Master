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
    # Prefer an explicit website link from the discovery provider. A DEX chart
    # URL in a generic "project_url" field is not an issuer/project homepage.
    links = candidate.get("links")
    if isinstance(links, list):
        for item in links:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "").casefold()
            value = item.get("url")
            if kind in {"website", "official_website", "homepage", "web"} and isinstance(value, str):
                if value.strip().startswith("https://"):
                    return value.strip()
    for key in ("official_website", "website"):
        value = candidate.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = candidate.get("project_url")
    if isinstance(value, str) and value.strip():
        from urllib.parse import urlparse
        host = (urlparse(value.strip()).hostname or "").lower().removeprefix("www.")
        provider_hosts = {
            "dexscreener.com", "geckoterminal.com", "dextools.io",
            "coinmarketcap.com", "coingecko.com",
        }
        if host and not any(host == item or host.endswith("." + item) for item in provider_hosts):
            return value.strip()
    return None


def _discovery_contact_candidates(candidate: dict) -> list[dict]:
    links = candidate.get("links")
    if not isinstance(links, list):
        return []
    accepted = {
        "telegram": "DISCOVERY_SOURCE_TELEGRAM",
        "discord": "DISCOVERY_SOURCE_DISCORD",
        "twitter": "DISCOVERY_SOURCE_X",
        "x": "DISCOVERY_SOURCE_X",
        "linkedin": "DISCOVERY_SOURCE_LINKEDIN",
    }
    results, seen = [], set()
    for item in links[:30]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").casefold()
        value = item.get("url") or item.get("handle")
        if kind not in accepted or not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        if item.get("url"):
            from urllib.parse import urlparse
            parsed = urlparse(value)
            host = (parsed.hostname or "").lower().removeprefix("www.")
            allowed = {
                "telegram": {"t.me", "telegram.me"},
                "discord": {"discord.gg", "discord.com"},
                "twitter": {"x.com", "twitter.com"},
                "x": {"x.com", "twitter.com"},
                "linkedin": {"linkedin.com"},
            }[kind]
            if parsed.scheme != "https" or host not in allowed or parsed.username or parsed.password:
                continue
        key = (accepted[kind], value.casefold())
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "channel_type": accepted[kind], "channel_value": value,
            "source_urls": candidate.get("source_urls", []),
            "verification_status": "DISCOVERY_SOURCE_LINK_NOT_YET_VERIFIED_ON_OFFICIAL_SITE",
            "review_status": "UNREVIEWED", "qualification_effect": "NONE",
        })
    return results


def _service_opportunities(market_gap: dict, liquidity_activity: dict, payment: dict) -> list[dict]:
    opportunities = []
    for signal in market_gap.get("signals", []):
        if not isinstance(signal, dict):
            continue
        code = signal.get("code")
        if code == "CEX_WIDE_SPREAD_OR_THIN_DEPTH":
            service = "CEX_MARKET_MAKING_AND_LIQUIDITY_MANAGEMENT"
        elif code in {
            "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
            "LIMITED_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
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
    for finding in liquidity_activity.get("findings", []):
        if not isinstance(finding, dict) or finding.get("signal_category") != "LIQUIDITY_QUALITY_PROBLEM":
            continue
        opportunities.append({
            "service": "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT",
            "signal_code": "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN",
            "severity": "REVIEW",
            "evidence": finding.get("excerpt"),
            "source_url": finding.get("source_url"),
            "source_type": "FIRST_PARTY_MARKET_QUALITY_STATEMENT",
            "human_review_required": True,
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
    """Research market activity first; a missing website never suppresses market evidence."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 20:
        raise ValueError("max_candidates must be between 1 and 20")
    if isinstance(max_contact_pages, bool) or not isinstance(max_contact_pages, int) or not 1 <= max_contact_pages <= 5:
        raise ValueError("max_contact_pages must be between 1 and 5")

    selected = [item for item in candidates[:max_candidates] if isinstance(item, dict)]
    projects, errors = [], []
    website_count = 0
    first_party_pages_fetched = 0
    contact_channels_found = 0

    for candidate in selected:
        name, website = _project_name(candidate), _project_url(candidate)
        if website:
            website_count += 1

        # Exact-address market observations are assessed independently of any
        # website or company attribution. This keeps the workflow identity-free.
        try:
            market_gap = detect_market_gap_signals(
                candidate, observed_at=candidate.get("observed_at"),
            )
        except Exception as exc:
            market_gap = {"status": "MARKET_DATA_RESEARCH_FAILED", "signals": [],
                          "error_type": type(exc).__name__}
            errors.append({
                "token_symbol": candidate.get("token_symbol"),
                "stage": "MARKET_DATA_RESEARCH", "error_type": type(exc).__name__,
            })

        page = None
        liquidity = {"findings": [], "status": "NOT_RUN"}
        hft = {"findings": [], "status": "NOT_RUN"}
        payment = {"findings": [], "potential_crypto_payment_integration_fit": False,
                   "status": "NOT_RUN"}
        first_party_status = "NO_OFFICIAL_WEBSITE_IN_DISCOVERY_METADATA"

        if website:
            try:
                page = inspect_first_party_page(website, website, purpose="company")
                first_party_pages_fetched += 1
                observation = {
                    "purpose": "company", "source_url": page["source_url"],
                    "page_title": page.get("page_title") or name,
                    "extracted_text": page.get("text", ""),
                    "retrieved_at": page["retrieved_at"],
                    "status": "UNREVIEWED", "qualification_effect": "NONE",
                }
                liquidity = detect_liquidity_need_candidate(
                    observation, official_website=website,
                )
                hft = assess_hft_first_party_observation(
                    observation, official_website=website,
                )
                payment = assess_crypto_payment_first_party_observation(
                    observation, official_website=website,
                )
                first_party_status = "FETCHED"
            except Exception as exc:
                first_party_status = "FETCH_FAILED"
                errors.append({
                    "token_symbol": candidate.get("token_symbol"),
                    "stage": "FIRST_PARTY_RESEARCH", "error_type": type(exc).__name__,
                })

        opportunities = _service_opportunities(market_gap, liquidity, payment)

        # Public social/contact links supplied by discovery are retained even
        # when no website exists. They remain explicitly unverified candidates.
        public_contacts = _discovery_contact_candidates(candidate)
        contact_research = {
            "candidate_count": 0, "pages_inspected": 0, "errors": [],
        }
        if opportunities and website and first_party_status == "FETCHED":
            try:
                contacts = discover_company_contact_channels(
                    official_website=website, company_name=name,
                    max_pages=max_contact_pages,
                )
                page_contacts = contacts.get("candidates", [])
                if isinstance(page_contacts, list):
                    public_contacts.extend(page_contacts)
                contact_research = {
                    "candidate_count": len(page_contacts) if isinstance(page_contacts, list) else 0,
                    "pages_inspected": contacts.get("pages_inspected", 0),
                    "errors": contacts.get("errors", []),
                }
            except Exception as exc:
                contact_research["errors"].append({"error_type": type(exc).__name__})
                errors.append({
                    "token_symbol": candidate.get("token_symbol"),
                    "stage": "PUBLIC_CONTACT_RESEARCH", "error_type": type(exc).__name__,
                })

        deduplicated_contacts = []
        seen_contacts = set()
        for contact in public_contacts:
            if not isinstance(contact, dict):
                continue
            key = (
                contact.get("channel_type"),
                str(contact.get("channel_value", "")).casefold(),
            )
            if key not in seen_contacts:
                seen_contacts.add(key)
                deduplicated_contacts.append(contact)
        contact_channels_found += len(deduplicated_contacts)

        prospect_status = (
            "REVIEWABLE_PROSPECT" if opportunities
            else "NO_SERVICE_RELEVANT_WEAKNESS_FOUND"
        )
        projects.append({
            "project_name": name, "token_symbol": candidate.get("token_symbol"),
            "chain_id": candidate.get("chain_id"),
            "token_address": candidate.get("token_address"),
            "official_website": website,
            "official_website_status": first_party_status,
            "market_source_urls": candidate.get("source_urls", []),
            "market_observations": candidate.get("market_observations", {}),
            "market_observed_at": candidate.get("observed_at"),
            "first_party_research": {
                "status": first_party_status,
                "source_url": page.get("source_url") if page else None,
                "page_title": page.get("page_title", "") if page else "",
                "retrieved_at": page.get("retrieved_at") if page else None,
                "liquidity_activity": liquidity,
                "hft_activity": hft,
                "crypto_payment_activity": payment,
            },
            "market_gap_assessment": market_gap,
            "service_opportunities": opportunities,
            "public_contacts": deduplicated_contacts,
            "contact_research": {
                "candidate_count": len(deduplicated_contacts),
                "official_site_candidate_count": contact_research["candidate_count"],
                "pages_inspected": contact_research["pages_inspected"],
                "errors": contact_research["errors"],
            },
            "prospect_status": prospect_status,
            "review_status": "UNREVIEWED", "qualification_usable": False,
            "qualification_effect": "NONE", "outreach_sent": False,
            "limitations": [
                "Legal-entity identity and token-to-company attribution are not required.",
                "Market metrics are source-attributed observations, not proof of executable depth or persistent weakness.",
                "A market signal is a review candidate, not a confirmed diagnosis; human review is required.",
                "Crypto payment fit is assessed only from reviewed first-party product activity; unobserved support is not proof of absence.",
                "Public social links from discovery metadata are unverified contact candidates.",
                "No qualification decision or prospect outreach is performed.",
            ],
        })

    prospects = [item for item in projects if item["prospect_status"] == "REVIEWABLE_PROSPECT"]
    opportunity_counts = {}
    for prospect in prospects:
        for opportunity in prospect["service_opportunities"]:
            service = opportunity.get("service", "UNSPECIFIED")
            opportunity_counts[service] = opportunity_counts.get(service, 0) + 1

    return {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
        "candidates_considered": len(selected),
        "max_candidates": max_candidates,
        "projects_researched": len(projects),
        "official_website_count": website_count,
        "missing_official_website_count": len(projects) - website_count,
        "first_party_pages_fetched": first_party_pages_fetched,
        "contact_channels_found": contact_channels_found,
        "prospect_count": len(prospects),
        "service_opportunity_counts": opportunity_counts,
        "projects": projects,
        "prospects": prospects,
        "errors": errors,
        "safety": {
            "legal_entity_identity_required": False,
            "company_records_created": 0,
            "token_to_company_attribution_required": False,
            "qualification_usable": False,
            "outreach_sent": False,
            "paid_services_required": False,
        },
    }
