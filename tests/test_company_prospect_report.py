from bd_master.research.company_prospect_report import build_company_prospect_report


def _attributed_candidate(status="MARKET_GAP_RESEARCH_CANDIDATE"):
    return {
        "token_symbol": "EXM",
        "chain_id": "ethereum",
        "token_address": "0x" + "a" * 40,
        "company_attribution": {
            "attribution_status": "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP",
            "company_name": "Example Foundation",
            "official_website": "https://example.org",
            "source_page_url": "https://example.org/token",
            "source_page_title": "Token registry",
            "excerpt": "Official evidence excerpt",
            "observed_at": "2026-12-30T12:00:00+00:00",
            "chain_id": "ethereum",
            "token_address": "0x" + "a" * 40,
            "company_relationship_roles": ["DEVELOPER"],
        },
        "market_observations": {
            "dex_pool_liquidity_usd": 100_000,
            "dex_pool_volume_24h_usd": 900_000,
            "dex_market_liquidity_usd": 120_000,
            "dex_market_volume_24h_usd": 950_000,
            "cmc_dex_metric_scope": "TOKEN_DEX_SEARCH_AGGREGATE",
        },
        "source_urls": ["https://api.dexscreener.com/test"],
        "dex_market_research": {
            "status": "OBSERVED",
            "observed_at": "2026-12-31T01:00:00+00:00",
            "source_url": "https://api.dexscreener.com/test",
            "pair_count": 2,
            "primary_pair": {
                "dex_id": "uniswap",
                "pair_address": "0x" + "b" * 40,
                "pair_url": "https://dexscreener.com/ethereum/pool",
                "liquidity_usd": 100_000,
                "volume_24h_usd": 900_000,
            },
            "aggregation_policy": "Highest-liquidity individual pool only; no cross-pool sums.",
        },
        "market_gap_assessment": {
            "metrics_used": {
                "dex_pool_liquidity_usd": 100_000,
                "dex_pool_volume_24h_usd": 900_000,
            },
            "signals": [{
                "code": "HIGH_VOLUME_TO_POOL_LIQUIDITY",
                "severity": "MEDIUM",
                "observed_value": 9.0,
                "threshold": "reported 24h volume / reported individual-pool liquidity >= 5x",
                "interpretation": "High turnover relative to the observed pool; validate slippage and persistence.",
                "service_opportunity": "LIQUIDITY_TURNOVER_CONTEXT_REQUIRES_REVIEW",
            }],
            "automated_prospect_decision": {
                "status": status,
                "human_review_required": True,
                "priority_score": 88,
                "priority_band": "HIGH",
                "matched_service_opportunities": ["LIQUIDITY_TURNOVER_CONTEXT_REQUIRES_REVIEW"],
            },
        },
    }


def test_company_report_aggregates_only_verified_token_attribution_and_requires_human_review():
    candidate = _attributed_candidate()
    contacts = [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "candidates": [{
            "channel_type": "OFFICIAL_WORK_EMAIL",
            "channel_value": "partnerships@example.org",
            "verification_status": "PUBLISHED_BY_COMPANY",
        }],
    }]
    report = build_company_prospect_report([candidate], contacts)
    assert report["company_count"] == 1
    company = report["companies"][0]
    assert company["company_prospect_status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert company["matched_service_opportunities"] == ["LIQUIDITY_TURNOVER_CONTEXT_REQUIRES_REVIEW"]
    assert company["contact_channel_count"] == 1
    assert company["decision_maker_required"] is True
    assert company["decision_maker_found"] is False
    assert company["market_gap_research_candidate_count"] == 1
    assert company["market_gap_evidence"][0]["primary_pair"]["pair_url"] == (
        "https://dexscreener.com/ethereum/pool"
    )
    assert company["market_gap_evidence"][0]["aggregation_policy"].startswith(
        "Highest-liquidity individual pool"
    )
    assert company["market_gap_evidence"][0]["market_observations"]["dex_pool_volume_24h_usd"] == 900_000
    assert company["market_gap_evidence"][0]["market_observations"]["cmc_dex_metric_scope"] == (
        "TOKEN_DEX_SEARCH_AGGREGATE"
    )
    assert company["market_gap_evidence"][0]["source_urls"] == [
        "https://api.dexscreener.com/test"
    ]
    assert company["qualification_usable"] is False
    assert company["human_review_required"] is True
    assert report["market_gap_research_candidate_count"] == 1


def test_unverified_ticker_match_does_not_create_company_prospect():
    candidate = {
        "token_symbol": "EXM",
        "chain_id": "ethereum",
        "token_address": "0x" + "a" * 40,
        "company_attribution": {"attribution_status": "UNVERIFIED"},
        "market_gap_assessment": {
            "signals": [{"code": "LOW_POOL_LIQUIDITY"}],
            "automated_prospect_decision": {
                "status": "MARKET_GAP_RESEARCH_CANDIDATE",
                "human_review_required": True,
                "priority_score": 90,
                "priority_band": "HIGH",
            },
        },
    }
    report = build_company_prospect_report([candidate])
    assert report["company_count"] == 0
    assert report["market_gap_research_candidate_count"] == 0


def test_attributed_company_without_market_gap_is_retained_as_research_only():
    candidate = _attributed_candidate(status="NO_REVIEWABLE_MARKET_GAP")
    candidate["market_gap_assessment"]["signals"] = []
    report = build_company_prospect_report([candidate])
    assert report["company_count"] == 1
    assert report["companies"][0]["company_prospect_status"] == "ATTRIBUTED_COMPANY_RESEARCH_ONLY"


def test_activity_based_service_fit_and_contact_are_aggregated_without_procurement():
    service_reports = [{
        "companies": [{
            "company_name": "Payment Platform",
            "official_website": "https://payments.example",
            "activity_based_service_fit_candidate": True,
            "payment_platform_activity_observed": True,
            "crypto_payment_support_not_observed_in_reviewed_pages": True,
            "service_provider_or_competitor_candidate": False,
            "qualification_usable": False,
            "qualification_effect": "NONE",
        }],
    }]
    contacts = [{
        "company_name": "Payment Platform",
        "official_website": "https://payments.example",
        "candidates": [{
            "channel_type": "OFFICIAL_TELEGRAM",
            "channel_value": "https://t.me/paymentplatform",
            "verification_status": "LINKED_FROM_OFFICIAL_DOMAIN",
            "source_url": "https://payments.example/contact",
        }],
    }]
    report = build_company_prospect_report(
        [], contact_reports=contacts, service_opportunity_reports=service_reports,
    )
    assert report["company_count"] == 1
    assert report["activity_based_service_fit_candidate_count"] == 1
    company = report["companies"][0]
    assert company["company_prospect_status"] == "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE"
    assert company["matched_service_opportunities"] == [
        "CRYPTO_PAYMENT_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW", "PAYMENT_PLATFORM_ACTIVITY",
    ]
    assert "service_research_priority_score" not in company
    assert company["priority_score"] == 0
    assert company["priority_score_basis"].startswith("TOKEN_MARKET_GAP_TRIAGE_SCORE_ONLY")
    assert company["contact_channel_count"] == 1
    assert company["decision_maker_required"] is False
    assert company["qualification_usable"] is False


def test_unified_report_surfaces_first_party_liquidity_quality_weakness_as_unreviewed():
    service_reports = [{
        "companies": [{
            "company_name": "Thin Book Exchange",
            "official_website": "https://thinbook.example",
            "activity_based_service_fit_candidate": True,
            "market_quality_concern_observed": True,
            "market_quality_findings": [{
                "signal_category": "LIQUIDITY_QUALITY_PROBLEM",
                "signal_phrase": "thin liquidity",
                "excerpt": "Our new market has thin liquidity.",
                "source_url": "https://thinbook.example/markets",
                "retrieved_at": "2026-12-30T12:00:00+00:00",
            }],
            "service_provider_or_competitor_candidate": False,
        }],
    }]
    report = build_company_prospect_report([], service_opportunity_reports=service_reports)
    company = report["companies"][0]
    assert company["company_prospect_status"] == "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE"
    assert "CEX_DEX_LIQUIDITY_REQUIRES_MARKET_DATA_CORROBORATION" in company["matched_service_opportunities"]
    assert company["business_weaknesses"][0]["signal_code"] == "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN"
    assert company["business_weaknesses"][0]["qualification_usable"] is False


def test_existing_service_provider_is_not_promoted_as_a_payment_integration_candidate():
    service_reports = [{
        "companies": [{
            "company_name": "Existing Crypto Provider",
            "official_website": "https://provider.example",
            "activity_based_service_fit_candidate": False,
            "payment_platform_activity_observed": True,
            "crypto_payment_support_observed": True,
            "service_provider_or_competitor_candidate": True,
        }],
    }]
    report = build_company_prospect_report([], service_opportunity_reports=service_reports)
    company = report["companies"][0]
    assert company["company_prospect_status"] == "SERVICE_PROVIDER_OR_COMPETITOR_RESEARCH"
    assert "EXISTING_CRYPTO_PAYMENT_PROVIDER" in company["matched_service_opportunities"]



def test_company_prospect_report_retains_unverified_decision_maker_candidates():
    service_reports = [{
        "companies": [{
            "company_name": "Example Protocol",
            "official_website": "https://example.org",
            "decision_maker_required": True,
            "decision_maker_found": False,
            "decision_maker_candidates": [{
                "full_name": "Jane Example",
                "observed_title": "Head of Markets",
                "role_status": "UNKNOWN",
                "decision_authority_status": "UNKNOWN",
                "source_excerpt": "Jane Example — Head of Markets",
                "source_url": "https://example.org/team",
            }],
            "decision_maker_candidate_count": 1,
            "activity_based_service_fit_candidate": True,
            "service_provider_or_competitor_candidate": False,
            "qualification_usable": False,
            "qualification_effect": "NONE",
        }],
    }]
    report = build_company_prospect_report([], service_opportunity_reports=service_reports)
    company = report["companies"][0]
    assert company["decision_maker_required"] is True
    assert company["decision_maker_found"] is False
    assert company["decision_maker_candidate_count"] == 1
    assert company["decision_maker_candidates"][0]["source_url"] == "https://example.org/team"
