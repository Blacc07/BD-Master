"""Company-level prospect views assembled only from verified token attribution."""
from __future__ import annotations


def build_company_prospect_report(
    candidates: list[dict], contact_reports: list[dict] | None = None,
    service_opportunity_reports: list[dict] | None = None,
) -> dict:
    """Aggregate market-gap signals to a company only after verified attribution."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if contact_reports is None:
        contact_reports = []
    if not isinstance(contact_reports, list):
        raise ValueError("contact_reports must be a list")
    if service_opportunity_reports is None:
        service_opportunity_reports = []
    if not isinstance(service_opportunity_reports, list):
        raise ValueError("service_opportunity_reports must be a list")

    grouped: dict[tuple[str, str], dict] = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        attribution = candidate.get("company_attribution", {})
        if not isinstance(attribution, dict) or attribution.get(
            "attribution_status"
        ) != "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP":
            continue
        name = attribution.get("company_name")
        website = attribution.get("official_website")
        if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
            continue
        key = (name.casefold(), website.casefold())
        group = grouped.setdefault(key, {
            "company_name": name,
            "official_website": website,
            "attribution_evidence": [],
            "token_candidates": [],
            "business_weaknesses": [],
            "market_gap_evidence": [],
            "matched_service_opportunities": set(),
            "priority_score": 0.0,
            "priority_band": "LOW",
            "market_gap_research_candidate_count": 0,
            "contact_channels": [],
        })
        group["attribution_evidence"].append({
            "source_page_url": attribution.get("source_page_url"),
            "source_page_title": attribution.get("source_page_title"),
            "excerpt": attribution.get("excerpt"),
            "observed_at": attribution.get("observed_at"),
            "chain_id": attribution.get("chain_id"),
            "token_address": attribution.get("token_address"),
            "company_relationship_roles": attribution.get("company_relationship_roles", []),
        })
        decision = candidate.get("market_gap_assessment", {}).get(
            "automated_prospect_decision", {}
        )
        assessment = candidate.get("market_gap_assessment", {})
        signals = assessment.get("signals", [])
        token_decision = decision.get("status")
        if token_decision == "MARKET_GAP_RESEARCH_CANDIDATE":
            group["market_gap_research_candidate_count"] += 1
        score = decision.get("priority_score", 0)
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            group["priority_score"] = max(group["priority_score"], float(score))
        band = decision.get("priority_band")
        if band in {"HIGH", "MEDIUM", "LOW"}:
            if {"HIGH": 3, "MEDIUM": 2, "LOW": 1}[band] > {
                "HIGH": 3, "MEDIUM": 2, "LOW": 1
            }[group["priority_band"]]:
                group["priority_band"] = band
        for signal in signals if isinstance(signals, list) else []:
            if not isinstance(signal, dict):
                continue
            weakness = {
                "signal_code": signal.get("code"),
                "severity": signal.get("severity"),
                "observed_value": signal.get("observed_value"),
                "threshold": signal.get("threshold"),
                "interpretation": signal.get("interpretation"),
                "service_opportunity": signal.get("service_opportunity"),
            }
            if weakness not in group["business_weaknesses"]:
                group["business_weaknesses"].append(weakness)
            if isinstance(signal.get("service_opportunity"), str):
                group["matched_service_opportunities"].add(
                    signal["service_opportunity"]
                )
        dex_evidence = candidate.get("dex_market_research")
        market_observations = candidate.get("market_observations")
        market_observations = market_observations if isinstance(market_observations, dict) else {}
        observation_keys = (
            "market_cap_usd", "fdv_usd", "volume_24h_usd", "liquidity_usd",
            "dex_pool_volume_24h_usd", "dex_pool_liquidity_usd",
            "dex_market_volume_24h_usd", "dex_market_liquidity_usd",
            "cmc_dex_metric_scope", "dex_pool_source_url", "dex_pool_pair_address",
            "dex_pool_dex_id", "cex_spread_bps_max", "cex_depth_1pct_usd_min",
            "cex_asset_mapping_status", "cex_asset_mapping_verified",
            "cex_bid_depth_50bps_quote_notional_min", "cex_ask_depth_50bps_quote_notional_min",
            "cex_total_depth_50bps_quote_notional_min", "cex_bid_depth_100bps_quote_notional_min",
            "cex_ask_depth_100bps_quote_notional_min", "cex_total_depth_100bps_quote_notional_min",
            "cex_bid_depth_200bps_quote_notional_min", "cex_ask_depth_200bps_quote_notional_min",
            "cex_total_depth_200bps_quote_notional_min",
        )
        observed_metrics = {
            key: market_observations[key]
            for key in observation_keys if key in market_observations
        }
        if isinstance(dex_evidence, dict) or observed_metrics:
            dex_evidence = dex_evidence if isinstance(dex_evidence, dict) else {}
            evidence_row = {
                "chain_id": candidate.get("chain_id"),
                "token_address": candidate.get("token_address"),
                "status": dex_evidence.get("status", "MARKET_OBSERVATIONS_ONLY"),
                "observed_at": dex_evidence.get("observed_at"),
                "source_url": dex_evidence.get("source_url"),
                "source_urls": candidate.get("source_urls", []),
                "pair_count": dex_evidence.get("pair_count"),
                "primary_pair": dex_evidence.get("primary_pair"),
                "aggregation_policy": dex_evidence.get("aggregation_policy"),
                "market_observations": observed_metrics,
                "market_gap_metrics": assessment.get("metrics_used", {}),
            }
            if evidence_row not in group["market_gap_evidence"]:
                group["market_gap_evidence"].append(evidence_row)
        group["token_candidates"].append({
            "token_symbol": candidate.get("token_symbol"),
            "chain_id": candidate.get("chain_id"),
            "token_address": candidate.get("token_address"),
            "market_gap_status": token_decision or "NOT_QUALIFIED",
            "priority_score": score,
        })

    for report in service_opportunity_reports:
        if not isinstance(report, dict):
            continue
        for company in report.get("companies", []):
            if not isinstance(company, dict):
                continue
            name = company.get("company_name")
            website = company.get("official_website")
            if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
                continue
            key = (name.casefold(), website.casefold())
            group = grouped.setdefault(key, {
                "company_name": name,
                "official_website": website,
                "attribution_evidence": [],
                "token_candidates": [],
                "business_weaknesses": [],
                "matched_service_opportunities": set(),
                "priority_score": 0.0,
                "priority_band": "LOW",
                "market_gap_research_candidate_count": 0,
                "contact_channels": [],
                "decision_maker_candidates": [],
                "decision_maker_candidate_count": 0,
                "service_research_context": [],
            })
            group["service_opportunity_research"] = company
            if company.get("company_identity_status"):
                group["company_identity_status"] = company["company_identity_status"]
                group["identity_candidate_id"] = company.get("identity_candidate_id")
                group["domain_candidate_id"] = company.get("domain_candidate_id")
                group["candidate_domain"] = company.get("candidate_domain")
                group["identity_evidence"] = company.get("identity_evidence")
            for finding in company.get("market_quality_findings", []):
                if not isinstance(finding, dict):
                    continue
                weakness = {
                    "signal_code": "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN",
                    "severity": "REQUIRES_MARKET_DATA_CORROBORATION",
                    "observed_value": finding.get("signal_phrase"),
                    "threshold": None,
                    "interpretation": (
                        "Company-published concern only. Corroborate against exact asset, pair, "
                        "venue, depth, spread and observation-window metrics before qualification."
                    ),
                    "service_opportunity": "CEX_DEX_LIQUIDITY",
                    "source_url": finding.get("source_url"),
                    "excerpt": finding.get("excerpt"),
                    "observed_at": finding.get("retrieved_at"),
                    "qualification_usable": False,
                }
                if weakness not in group["business_weaknesses"]:
                    group["business_weaknesses"].append(weakness)
            group["service_research_context"] = sorted(set(
                group.get("service_research_context", []) + (company.get("research_context") or [])
            ))
            for person in company.get("decision_maker_candidates", []):
                if isinstance(person, dict) and person not in group["decision_maker_candidates"]:
                    group["decision_maker_candidates"].append(person)
            group["activity_based_service_fit_candidate"] = bool(company.get("activity_based_service_fit_candidate"))
            group["service_provider_or_competitor_candidate"] = bool(company.get("service_provider_or_competitor_candidate"))
            if company.get("hft_activity_observed"):
                group["matched_service_opportunities"].add("HFT_ACTIVITY_REQUIRES_INDEPENDENT_VERIFICATION")
            if company.get("market_making_activity_observed"):
                group["matched_service_opportunities"].add("MARKET_MAKING_PROVIDER_ACTIVITY_REQUIRES_REVIEW")
            if company.get("other_trading_activity_observed"):
                group["matched_service_opportunities"].add("GENERAL_TRADING_ACTIVITY_CONTEXT")
            if company.get("market_quality_concern_observed"):
                group["matched_service_opportunities"].add("CEX_DEX_LIQUIDITY_REQUIRES_MARKET_DATA_CORROBORATION")
            if company.get("market_expansion_activity_observed"):
                group["matched_service_opportunities"].add("MARKET_EXPANSION_ACTIVITY")
            if company.get("payment_platform_activity_observed"):
                group["matched_service_opportunities"].add("PAYMENT_PLATFORM_ACTIVITY")
            if company.get("crypto_payment_support_not_observed_in_reviewed_pages"):
                group["matched_service_opportunities"].add("CRYPTO_PAYMENT_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW")
            if company.get("crypto_payment_support_observed"):
                group["matched_service_opportunities"].add("EXISTING_CRYPTO_PAYMENT_PROVIDER")
            if company.get("service_provider_or_competitor_candidate"):
                group["matched_service_opportunities"].add("SERVICE_PROVIDER_OR_COMPETITOR_RESEARCH")
    for report in contact_reports:
        if not isinstance(report, dict):
            continue
        name = report.get("company_name")
        website = report.get("official_website")
        if not isinstance(name, str) or not isinstance(website, str):
            continue
        group = grouped.get((name.casefold(), website.casefold()))
        if group is None:
            continue
        for channel in report.get("candidates", []):
            if isinstance(channel, dict) and channel not in group["contact_channels"]:
                group["contact_channels"].append(channel)

    prospects = []
    for group in grouped.values():
        group["matched_service_opportunities"] = sorted(
            group["matched_service_opportunities"]
        )
        group["priority_score_basis"] = "TOKEN_MARKET_GAP_TRIAGE_SCORE_ONLY; human review is mandatory"
        group["company_prospect_status"] = (
            "MARKET_GAP_RESEARCH_CANDIDATE"
            if group["market_gap_research_candidate_count"]
            else "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE"
            if group.get("activity_based_service_fit_candidate")
            else "SERVICE_PROVIDER_OR_COMPETITOR_RESEARCH"
            if group.get("service_provider_or_competitor_candidate")
            else "UNREVIEWED_COMPANY_IDENTITY_RESEARCH_ONLY"
            if group.get("company_identity_status")
            else "COMPANY_SERVICE_RESEARCH_ONLY"
            if group.get("service_opportunity_research")
            else "ATTRIBUTED_COMPANY_RESEARCH_ONLY"
        )
        group["human_review_required"] = True
        group["decision_maker_required"] = True
        group["decision_maker_found"] = False
        unique_people = {}
        for person in group.get("decision_maker_candidates", []):
            if not isinstance(person, dict):
                continue
            person_key = person.get("person_key") or (
                str(person.get("full_name") or "").casefold(),
                str(person.get("observed_title") or "").casefold(),
                str(person.get("source_url") or "").casefold(),
            )
            unique_people.setdefault(person_key, person)
        group["decision_maker_candidates"] = list(unique_people.values())
        group["decision_maker_candidate_count"] = len(group["decision_maker_candidates"])
        group["contact_channel_count"] = len(group["contact_channels"])
        group["qualification_effect"] = "NONE"
        group["qualification_usable"] = False
        group["interpretation"] = (
            "Token market-gap observations are triage candidates only and require human "
            "validation of exact asset, venue, pool scope, persistence and company attribution. "
            "Company service signals are separately sourced from official pages; provider "
            "activity may indicate a competitor or partner, not a service prospect."
        )
        prospects.append(group)
    prospects.sort(
        key=lambda item: (
            item["company_prospect_status"] == "MARKET_GAP_RESEARCH_CANDIDATE",
            item["priority_score"],
            item["company_name"].casefold(),
        ),
        reverse=True,
    )
    return {
        "record_type": "ATTRIBUTED_COMPANY_PROSPECT_REPORT",
        "company_count": len(prospects),
        "activity_based_service_fit_candidate_count": sum(
            item.get("company_prospect_status") == "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE"
            for item in prospects
        ),
        "service_provider_or_competitor_count": sum(
            item.get("company_prospect_status") == "SERVICE_PROVIDER_OR_COMPETITOR_RESEARCH"
            for item in prospects
        ),
        "market_gap_research_candidate_count": sum(
            item["company_prospect_status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
            for item in prospects
        ),
        "companies_without_verified_decision_makers_retained": True,
        "companies": prospects,
        "qualification_effect": "NONE",
        "outreach_sent": False,
    }
