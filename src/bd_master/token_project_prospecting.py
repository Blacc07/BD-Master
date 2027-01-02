"""Token-led project weakness research without legal-entity identity gating."""
from __future__ import annotations

from datetime import datetime, timezone
import re

from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.research.first_party import inspect_first_party_page, fetch_discovered_research_pages
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.research.liquidity_need import detect_liquidity_need_candidate
from bd_master.research.market_gap_signals import detect_market_gap_signals
from bd_master.research.buying_intent import classify_buying_intent
from bd_master.research.buyer_readiness import assess_buyer_readiness
from bd_master.research.market_quality_profile import build_market_quality_profile
from bd_master.research.chain_registry import resolve_network_id
from bd_master.research.people_discovery import extract_company_people_candidates
from bd_master.sources.dex_screener_market_provider import canonical_network_id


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



def _public_buying_intent_candidates(page: dict | None, *, source_type: str) -> list[dict]:
    """Extract bounded public request/trigger excerpts; keep unknown dates unknown."""
    if not isinstance(page, dict):
        return []
    text = page.get("text") or page.get("extracted_text")
    source_url = page.get("source_url")
    if not isinstance(text, str) or not text.strip() or not isinstance(source_url, str):
        return []
    title = page.get("page_title") or page.get("title") or "Official project page"
    retrieved_at = page.get("retrieved_at")
    if not isinstance(retrieved_at, str):
        return []
    patterns = re.compile(
        r"\b(?:RFQ|RFP|request for (?:proposal|quotation|quote)|tender|seeking|looking for|"
        r"inviting proposals|evaluating providers|selecting a provider|replace|replacing|"
        r"replacement|switch(?:ing)? provider|underperforming|dissatisfied|"
        r"market[ -]?making|market maker|liquidity provider|high[- ]frequency trading|HFT|"
        r"low[- ]latency execution|execution infrastructure|algorithmic trading infrastructure|"
        r"CEX/DEX liquidity|CEX liquidity|DEX liquidity|liquidity pool|order[- ]book liquidity|"
        r"liquidity depth|liquidity distribution|liquidity management|crypto payments?|"
        r"stablecoin payments?|payment gateway|payment processor|merchant settlement|"
        r"payment infrastructure|crypto payment integration|thin|weak|shallow|low|limited|"
        r"poor|wide|widening|fragmented|insufficient|inconsistent|TGE|token generation event|"
        r"exchange listing|listing date|token unlock|vesting unlock|funding round|raised)\b",
        re.IGNORECASE,
    )
    results, seen = [], set()
    for match in patterns.finditer(text[:1_000_000]):
        excerpt = " ".join(text[max(0, match.start() - 180):min(len(text), match.end() + 220)].split())
        if len(excerpt) > 700:
            excerpt = excerpt[:700]
        if excerpt.casefold() in seen:
            continue
        seen.add(excerpt.casefold())
        observation = {
            "source_url": source_url,
            "source_name": str(title)[:200],
            "source_type": source_type,
            "excerpt": excerpt,
            "published_at": page.get("published_at"),
            "retrieved_at": retrieved_at,
        }
        try:
            results.append(classify_buying_intent(observation))
        except (TypeError, ValueError):
            # Malformed dates or source metadata are not silently repaired.
            continue
        if len(results) >= 12:
            break
    return results


def _service_opportunities(market_gap: dict, liquidity_activity: dict, payment: dict, hft_activity: dict | None = None) -> list[dict]:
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
            "ACTIVE_LOW_LIQUIDITY_DEX_POOL",
        }:
            service = "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT"
        else:
            # Turnover and volume/liquidity ratios without an additional
            # measured depth/liquidity condition remain context, not weakness.
            continue
        opportunities.append({
            "service": service, "signal_code": code,
            "finding_class": "MARKET_CONDITION_REVIEW",
            "severity": signal.get("severity"),
            "evidence": signal.get("interpretation"),
            "observed_value": signal.get("observed_value"),
            "threshold": signal.get("threshold"),
            "evidence_scope": signal.get("evidence_scope"),
            "source_url": signal.get("source_url"),
            "pair_address": signal.get("pair_address"),
            "dex_id": signal.get("dex_id"),
            "source_type": "MARKET_DATA", "human_review_required": True,
            "qualification_usable": False, "qualification_effect": "NONE",
        })
    for finding in liquidity_activity.get("findings", []):
        if not isinstance(finding, dict) or finding.get("signal_category") != "LIQUIDITY_QUALITY_PROBLEM":
            continue
        opportunities.append({
            "service": "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT",
            "signal_code": "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN",
            "finding_class": "FIRST_PARTY_WEAKNESS_CLAIM_REVIEW",
            "severity": "REVIEW",
            "evidence": finding.get("excerpt"),
            "source_url": finding.get("source_url"),
            "page_title": finding.get("page_title"),
            "retrieved_at": finding.get("retrieved_at"),
            "source_type": "FIRST_PARTY_MARKET_QUALITY_STATEMENT",
            "human_review_required": True,
            "qualification_usable": False, "qualification_effect": "NONE",
        })
    # Explicit first-party descriptions are surfaced as service-fit research
    # candidates. They are not interpreted as evidence of a weakness or demand.
    for finding in (hft_activity or {}).get("findings", []):
        if not isinstance(finding, dict):
            continue
        category = finding.get("activity_category")
        if category == "MARKET_MAKING":
            service = "MARKET_MAKING_AND_LIQUIDITY_MANAGEMENT"
            code = "FIRST_PARTY_MARKET_MAKING_ACTIVITY"
        elif category == "LIQUIDITY_PROVISION":
            service = "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT"
            code = "FIRST_PARTY_LIQUIDITY_PROVISION_ACTIVITY"
        elif category == "HIGH_FREQUENCY_TRADING":
            service = "HFT_EXECUTION_INFRASTRUCTURE_REVIEW"
            code = "FIRST_PARTY_HFT_ACTIVITY"
        else:
            # Generic electronic/proprietary trading is not enough to infer
            # HFT capability gaps or market-making demand.
            continue
        opportunities.append({
            "service": service,
            "signal_code": code,
            "finding_class": "FIRST_PARTY_ACTIVITY_FIT_ONLY",
            "severity": "ACTIVITY_FIT_REVIEW",
            "evidence": finding.get("excerpt"),
            "activity_phrase": finding.get("activity_phrase"),
            "source_url": finding.get("source_url") or hft_activity.get("source_url"),
            "page_title": finding.get("page_title") or hft_activity.get("page_title"),
            "retrieved_at": finding.get("retrieved_at") or hft_activity.get("retrieved_at"),
            "source_type": "FIRST_PARTY_ACTIVITY",
            "interpretation": (
                "The official page explicitly describes related trading/liquidity activity. "
                "This establishes service relevance only; it does not establish a weakness, "
                "outsourcing requirement, or intent to purchase. Human review is required."
            ),
            "human_review_required": True,
            "qualification_usable": False,
            "qualification_effect": "NONE",
        })
    if payment.get("potential_crypto_payment_integration_fit") is True:
        payment_findings = payment.get("findings", [])
        evidence_finding = next(
            (item for item in payment_findings if isinstance(item, dict)
             and item.get("activity_category") == "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY"),
            None,
        )
        opportunities.append({
            "service": "CRYPTO_PAYMENT_INTEGRATION",
            "signal_code": "PAYMENT_PLATFORM_WITH_MERCHANT_ACTIVITY_CRYPTO_SUPPORT_NOT_OBSERVED",
            "finding_class": "POTENTIAL_INTEGRATION_FIT_REQUIRES_PRODUCT_REVIEW",
            "severity": "REVIEW",
            "evidence": evidence_finding.get("excerpt") if evidence_finding else (
                "First-party pages describe payment-platform/checkout and merchant/B2B activity, "
                "but crypto-payment support was not observed in the pages reviewed."
            ),
            "source_url": evidence_finding.get("source_url") if evidence_finding else payment.get("source_url"),
            "source_type": "FIRST_PARTY_PRODUCT_ACTIVITY",
            "human_review_required": True,
            "qualification_usable": False, "qualification_effect": "NONE",
        })
    return opportunities


def research_token_project_prospects(
    candidates: list[dict], *, max_candidates: int = 20, max_contact_pages: int = 3,
    market_history_by_asset: dict[str, list[dict]] | None = None,
) -> dict:
    """Research market activity first; a missing website never suppresses market evidence."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 20:
        raise ValueError("max_candidates must be between 1 and 20")
    if isinstance(max_contact_pages, bool) or not isinstance(max_contact_pages, int) or not 1 <= max_contact_pages <= 5:
        raise ValueError("max_contact_pages must be between 1 and 5")

    if market_history_by_asset is not None and not isinstance(market_history_by_asset, dict):
        raise ValueError("market_history_by_asset must be a mapping")
    market_history_by_asset = market_history_by_asset or {}
    selected = [item for item in candidates[:max_candidates] if isinstance(item, dict)]
    projects, errors = [], []
    website_count = 0
    first_party_pages_fetched = 0
    contact_channels_found = 0

    for candidate in selected:
        name, website = _project_name(candidate), _project_url(candidate)
        network_id = resolve_network_id(candidate.get("network_id") or candidate.get("chain_id"))
        network_id = canonical_network_id(str(network_id or "UNKNOWN"))
        asset_identifier = candidate.get("token_address") or candidate.get("asset_identifier")
        history_key = f"{network_id}|{asset_identifier}" if asset_identifier else ""
        market_quality_profile = build_market_quality_profile(
            market_history_by_asset.get(history_key, []),
            network_id=str(network_id or "UNKNOWN"),
            asset_identifier=str(asset_identifier or "UNKNOWN"),
        ) if network_id and asset_identifier else {
            "record_type": "THIRTY_DAY_MARKET_QUALITY_PROFILE",
            "history_available": False, "metric_group_count": 0, "metric_groups": [],
            "qualification_effect": "NONE", "outreach_authorized": False,
            "interpretation": "Exact network and asset identity unavailable; market history remains unknown.",
        }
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
        related_page_summaries = []
        buying_intent_signals = []
        readiness_pages = []
        decision_maker_candidates = []
        first_party_status = "NO_OFFICIAL_WEBSITE_IN_DISCOVERY_METADATA"

        if website:
            try:
                page = inspect_first_party_page(website, website, purpose="company")
                first_party_pages_fetched += 1
                buying_intent_signals.extend(_public_buying_intent_candidates(
                    page, source_type="FIRST_PARTY_PROJECT_HOMEPAGE",
                ))
                readiness_pages.append(page)
                people_result = extract_company_people_candidates(
                    official_website=website, company_name=name, page=page,
                )
                decision_maker_candidates.extend(people_result.get("candidates", []))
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
                payment_assessments = [payment]

                # The homepage alone often omits team, fundraising, tokenomics,
                # liquidity and payment detail. Inspect a small, category-bounded
                # set of linked official pages; the helper enforces same-site HTTPS,
                # public-address, size and timeout restrictions.
                try:
                    related = fetch_discovered_research_pages(
                        website, max_per_category=1,
                        include_categories=[
                            "market_activity", "payment_infrastructure",
                            "decision_makers", "fundraising", "tokenomics",
                        ],
                        category_limits={"decision_makers": 2},
                    )
                    for category in (
                        "market_activity", "payment_infrastructure",
                        "decision_makers", "fundraising", "tokenomics",
                    ):
                        for record in related.get("pages", {}).get(category, []):
                            if not isinstance(record, dict) or record.get("status") != "FETCHED_UNREVIEWED":
                                continue
                            related_observation = record.get("observation")
                            if not isinstance(related_observation, dict):
                                continue
                            first_party_pages_fetched += 1
                            buying_intent_signals.extend(_public_buying_intent_candidates(
                                related_observation, source_type="FIRST_PARTY_PROJECT_RESEARCH_PAGE",
                            ))
                            readiness_pages.append(related_observation)
                            related_page_summaries.append({
                                "purpose": category,
                                "source_url": related_observation.get("source_url"),
                                "page_title": related_observation.get("page_title", ""),
                                "retrieved_at": related_observation.get("retrieved_at"),
                            })
                            related_observation.update({
                                "status": "UNREVIEWED",
                                "qualification_effect": "NONE",
                            })
                            if category == "market_activity":
                                market_liquidity = detect_liquidity_need_candidate(
                                    related_observation, official_website=website,
                                )
                                liquidity["findings"].extend([
                                    {
                                        **finding,
                                        "source_url": related_observation.get("source_url"),
                                        "page_title": related_observation.get("page_title"),
                                        "retrieved_at": related_observation.get("retrieved_at"),
                                    }
                                    for finding in market_liquidity.get("findings", [])
                                    if isinstance(finding, dict)
                                ])
                                market_hft = assess_hft_first_party_observation(
                                    related_observation, official_website=website,
                                )
                                hft["findings"].extend([
                                    {
                                        **finding,
                                        "source_url": related_observation.get("source_url"),
                                        "page_title": related_observation.get("page_title"),
                                        "retrieved_at": related_observation.get("retrieved_at"),
                                    }
                                    for finding in market_hft.get("findings", [])
                                    if isinstance(finding, dict)
                                ])
                            elif category == "payment_infrastructure":
                                payment_assessments.append(
                                    assess_crypto_payment_first_party_observation(
                                        related_observation, official_website=website,
                                    )
                                )
                            elif category == "decision_makers":
                                people_result = extract_company_people_candidates(
                                    official_website=website, company_name=name,
                                    page=related_observation,
                                )
                                decision_maker_candidates.extend(
                                    people_result.get("candidates", [])
                                )
                except Exception as exc:
                    errors.append({
                        "token_symbol": candidate.get("token_symbol"),
                        "stage": "RELATED_FIRST_PARTY_PAGE_RESEARCH",
                        "error_type": type(exc).__name__,
                    })

                # Combine findings across the bounded set of official pages so
                # a payment platform and its merchant context can be evidenced
                # on different pages without treating unobserved support as absent.
                payment_findings = []
                for assessment in payment_assessments:
                    for finding in assessment.get("findings", []):
                        if isinstance(finding, dict):
                            payment_findings.append({
                                **finding,
                                "source_url": assessment.get("source_url"),
                                "page_title": assessment.get("page_title"),
                                "retrieved_at": assessment.get("retrieved_at"),
                            })
                payment_categories = {
                    item.get("activity_category") for item in payment_findings
                }
                platform_activity = "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY" in payment_categories
                merchant_activity = "MERCHANT_OR_B2B_ACTIVITY" in payment_categories
                crypto_support = "CRYPTO_PAYMENT_SUPPORT" in payment_categories
                payment = {
                    "record_type": "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY_CANDIDATE",
                    "findings": payment_findings,
                    "finding_count": len(payment_findings),
                    "payment_platform_activity_found": platform_activity,
                    "merchant_or_b2b_activity_found": merchant_activity,
                    "crypto_payment_support_found": crypto_support,
                    "potential_crypto_payment_integration_fit": (
                        platform_activity and merchant_activity and not crypto_support
                    ),
                    "status": "REVIEWABLE_INTEGRATION_FIT" if (
                        platform_activity and merchant_activity and not crypto_support
                    ) else "ACTIVITY_OBSERVED_REQUIRES_REVIEW",
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                    "qualification_effect": "NONE",
                }
                first_party_status = "FETCHED"
            except Exception as exc:
                first_party_status = "FETCH_FAILED"
                errors.append({
                    "token_symbol": candidate.get("token_symbol"),
                    "stage": "FIRST_PARTY_RESEARCH", "error_type": type(exc).__name__,
                })

        opportunities = _service_opportunities(market_gap, liquidity, payment, hft)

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
                "related_pages": related_page_summaries,
            },
            "market_gap_assessment": market_gap,
            "service_opportunities": opportunities,
            "buying_intent_signals": buying_intent_signals,
            "buying_intent_assessment_count": len(buying_intent_signals),
            "buying_intent_signal_count": sum(
                signal.get("classification") not in (None, "NO_DEMONSTRATED_NEED")
                for signal in buying_intent_signals if isinstance(signal, dict)
            ),
            "buyer_readiness": assess_buyer_readiness(readiness_pages),
            "market_quality_profile": market_quality_profile,
            "decision_maker_candidates": decision_maker_candidates[:30],
            "decision_maker_candidate_count": len(decision_maker_candidates),
            "decision_maker_verification_status": "UNREVIEWED_ROLE_AND_IDENTITY_CANDIDATES",
            "public_contacts": deduplicated_contacts,
            "contact_research": {
                "candidate_count": len(deduplicated_contacts),
                "official_site_candidate_count": contact_research["candidate_count"],
                "pages_inspected": contact_research["pages_inspected"],
                "errors": contact_research["errors"],
            },
            "market_signal_codes": [
                item.get("code") for item in market_gap.get("signals", [])
                if isinstance(item, dict) and isinstance(item.get("code"), str)
            ],
            "research_coverage": {
                "market_data_available": bool(candidate.get("market_observations")),
                "market_data_fields": sorted(
                    key for key, value in (candidate.get("market_observations") or {}).items()
                    if value is not None
                ) if isinstance(candidate.get("market_observations"), dict) else [],
                "first_party_page_fetched": first_party_status == "FETCHED",
                "first_party_activity_findings": (
                    len(liquidity.get("findings", []))
                    + len(hft.get("findings", []))
                    + len(payment.get("findings", []))
                ),
                "cex_orderbook_unverified": (
                    (candidate.get("market_observations") or {}).get("cex_asset_mapping_status")
                    == "SYMBOL_ONLY_UNVERIFIED"
                ) if isinstance(candidate.get("market_observations"), dict) else False,
                "cex_orderbook_review_context": (
                    (candidate.get("market_observations") or {}).get("cex_orderbook_snapshots", [])
                    if isinstance(candidate.get("market_observations"), dict) else []
                ),
                "contact_channels_found": len(deduplicated_contacts),
            },
            "prospect_status": prospect_status,
            "review_status": "UNREVIEWED", "qualification_usable": False,
            "qualification_effect": "NONE", "outreach_sent": False,
            "limitations": [
                "This research record does not establish legal-entity identity or token-to-company attribution; both remain mandatory eligibility checks before qualification.",
                "Market metrics are source-attributed observations, not proof of executable depth or persistent weakness.",
                "A market signal is a review candidate, not a confirmed diagnosis; human review is required.",
                "Crypto payment fit is assessed only from reviewed first-party product activity; unobserved support is not proof of absence.",
                "Public social links from discovery metadata are unverified contact candidates.",
                "No qualification decision or prospect outreach is performed.",
            ],
        })

    prospects = [item for item in projects if item["prospect_status"] == "REVIEWABLE_PROSPECT"]
    opportunity_counts = {}
    market_signal_counts = {}
    no_opportunity_reason_counts = {}
    for project in projects:
        for code in project.get("market_signal_codes", []):
            market_signal_counts[code] = market_signal_counts.get(code, 0) + 1
        if project["prospect_status"] != "REVIEWABLE_PROSPECT":
            coverage = project.get("research_coverage", {})
            if coverage.get("market_data_available") is False and coverage.get("first_party_page_fetched") is False:
                reason = "INSUFFICIENT_MARKET_AND_FIRST_PARTY_DATA"
            elif not project.get("market_signal_codes") and not coverage.get("first_party_activity_findings"):
                reason = "NO_RELEVANT_SIGNAL_OBSERVED_IN_AVAILABLE_EVIDENCE"
            elif project.get("market_signal_codes"):
                reason = "MARKET_SIGNAL_DID_NOT_MEET_SERVICE_REVIEW_RULE"
            else:
                reason = "ACTIVITY_FOUND_BUT_NOT_ENOUGH_FOR_SERVICE_FIT"
            no_opportunity_reason_counts[reason] = no_opportunity_reason_counts.get(reason, 0) + 1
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
        "buying_intent_assessment_count": sum(
            item.get("buying_intent_assessment_count", 0) for item in projects
        ),
        "buying_intent_signal_count": sum(
            item.get("buying_intent_signal_count", 0) for item in projects
        ),
        "buyer_readiness_profiles_built": len(projects),
        "market_quality_profiles_built": len(projects),
        "projects_with_market_history": sum(bool(item.get("market_quality_profile", {}).get("history_available")) for item in projects),
        "decision_maker_candidate_count": sum(item.get("decision_maker_candidate_count", 0) for item in projects),
        "buying_intent_classification_counts": {
            classification: sum(
                1 for project in projects for signal in project.get("buying_intent_signals", [])
                if signal.get("classification") == classification
            )
            for classification in sorted({
                signal.get("classification") for project in projects
                for signal in project.get("buying_intent_signals", [])
                if isinstance(signal, dict) and isinstance(signal.get("classification"), str)
            })
        },
        "market_signal_counts": market_signal_counts,
        "no_opportunity_reason_counts": no_opportunity_reason_counts,
        "research_coverage_counts": {
            "with_market_data": sum(bool(item.get("research_coverage", {}).get("market_data_available")) for item in projects),
            "with_first_party_page": sum(bool(item.get("research_coverage", {}).get("first_party_page_fetched")) for item in projects),
            "with_first_party_activity_findings": sum(bool(item.get("research_coverage", {}).get("first_party_activity_findings")) for item in projects),
            "with_unverified_cex_orderbook_context": sum(bool(item.get("research_coverage", {}).get("cex_orderbook_unverified")) for item in projects),
            "with_public_contact_candidates": sum(bool(item.get("public_contacts")) for item in projects),
        },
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
