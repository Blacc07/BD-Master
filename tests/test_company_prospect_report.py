from bd_master.research.company_prospect_report import build_company_prospect_report


def test_company_report_aggregates_only_verified_token_attribution_and_keeps_no_decision_maker():
    candidate = {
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
            "metrics_used": {"dex_pool_liquidity_usd": 100_000, "dex_pool_volume_24h_usd": 900_000},
            "signals": [{
                "code": "LOW_POOL_LIQUIDITY",
                "severity": "HIGH",
                "observed_value": 0.002,
                "threshold": "less than 0.5%",
                "interpretation": "Pool liquidity is low relative to market cap.",
                "service_opportunity": "DEX_LIQUIDITY_MANAGEMENT",
            }],
            "automated_prospect_decision": {
                "status": "AUTO_QUALIFIED_PROSPECT",
                "priority_score": 88,
                "priority_band": "HIGH",
                "matched_service_opportunities": ["DEX_LIQUIDITY_MANAGEMENT"],
                "purchase_intent_confirmed": False,
            },
        },
    }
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
    assert company["company_prospect_status"] == "AUTO_QUALIFIED_COMPANY_PROSPECT"
    assert company["matched_service_opportunities"] == ["DEX_LIQUIDITY_MANAGEMENT"]
    assert company["contact_channel_count"] == 1
    assert company["decision_maker_required"] is False
    assert company["decision_maker_found"] is False
    assert company["purchase_intent_confirmed"] is False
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


def test_unverified_ticker_match_does_not_create_company_prospect():
    candidate = {
        "token_symbol": "EXM",
        "chain_id": "ethereum",
        "token_address": "0x" + "a" * 40,
        "company_attribution": {"attribution_status": "UNVERIFIED"},
        "market_gap_assessment": {
            "signals": [{"code": "LOW_POOL_LIQUIDITY"}],
            "automated_prospect_decision": {
                "status": "AUTO_QUALIFIED_PROSPECT",
                "priority_score": 90,
                "priority_band": "HIGH",
            },
        },
    }
    report = build_company_prospect_report([candidate])
    assert report["company_count"] == 0
    assert report["auto_qualified_company_prospect_count"] == 0


def test_attributed_company_without_market_gap_is_retained_as_research_only():
    candidate = {
        "company_attribution": {
            "attribution_status": "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP",
            "company_name": "Example Foundation",
            "official_website": "https://example.org",
            "source_page_url": "https://example.org/token",
        },
        "market_gap_assessment": {
            "signals": [],
            "automated_prospect_decision": {"status": "NOT_QUALIFIED"},
        },
    }
    report = build_company_prospect_report([candidate])
    assert report["company_count"] == 1
    assert report["companies"][0]["company_prospect_status"] == "ATTRIBUTED_COMPANY_RESEARCH_ONLY"



def test_unified_report_includes_company_level_service_buyer_and_contact_without_token_attribution():
    service_reports = [{
        "companies": [{
            "company_name": "Payment Platform",
            "official_website": "https://payments.example",
            "potential_buyer_candidate": True,
            "explicit_liquidity_buyer_candidate": False,
            "explicit_crypto_payment_buyer_candidate": True,
            "service_provider_or_competitor_candidate": False,
            "research_priority_score": 80,
            "research_priority_band": "HIGH",
            "research_priority_reason": "Explicit payment integration intent",
            "qualification_usable": False,
            "purchase_intent_confirmed": False,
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
    assert report["service_buyer_research_candidate_count"] == 1
    company = report["companies"][0]
    assert company["company_prospect_status"] == "EXPLICIT_SERVICE_BUYER_RESEARCH_CANDIDATE"
    assert company["matched_service_opportunities"] == ["CRYPTO_PAYMENT_INTEGRATION"]
    assert company["service_research_priority_score"] == 80
    assert company["priority_score"] == 0
    assert company["priority_score_basis"].startswith("TOKEN_MARKET_GAP_SCORE_ONLY")
    assert company["contact_channel_count"] == 1
    assert company["decision_maker_required"] is False
    assert company["purchase_intent_confirmed"] is False
    assert company["qualification_usable"] is False



def test_unified_report_surfaces_first_party_liquidity_quality_weakness():
    service_reports = [{
        "companies": [{
            "company_name": "Thin Book Exchange",
            "official_website": "https://thinbook.example",
            "potential_buyer_candidate": False,
            "explicit_liquidity_buyer_candidate": False,
            "explicit_crypto_payment_buyer_candidate": False,
            "liquidity_need_context_candidate": True,
            "liquidity_need_findings": [{
                "status": "POTENTIAL_LIQUIDITY_NEED_REQUIRES_REVIEW",
                "findings": [{
                    "signal_category": "LIQUIDITY_QUALITY_PROBLEM",
                    "signal_phrase": "thin liquidity",
                    "excerpt": "Our new market has thin liquidity.",
                    "source_url": "https://thinbook.example/markets",
                    "retrieved_at": "2026-12-30T12:00:00+00:00",
                }],
            }],
            "service_provider_or_competitor_candidate": False,
            "research_priority_score": 60,
            "research_priority_band": "MEDIUM",
        }],
    }]
    report = build_company_prospect_report(
        [], service_opportunity_reports=service_reports,
    )
    company = report["companies"][0]
    assert company["company_prospect_status"] == "COMPANY_SERVICE_RESEARCH_ONLY"
    assert "CEX_DEX_LIQUIDITY" in company["matched_service_opportunities"]
    assert company["business_weaknesses"][0]["signal_code"] == "FIRST_PARTY_LIQUIDITY_QUALITY_PROBLEM"
    assert company["business_weaknesses"][0]["qualification_usable"] is False
    assert company["purchase_intent_confirmed"] is False



def test_explicit_hft_service_request_maps_to_hft_market_making():
    report = build_company_prospect_report(
        [],
        service_opportunity_reports=[{
            "companies": [{
                "company_name": "Exchange Operator",
                "official_website": "https://exchange.example",
                "potential_buyer_candidate": True,
                "explicit_hft_buyer_candidate": True,
                "explicit_liquidity_buyer_candidate": False,
                "explicit_crypto_payment_buyer_candidate": False,
                "service_provider_or_competitor_candidate": False,
                "research_priority_score": 80,
                "research_priority_band": "HIGH",
            }],
        }],
    )
    company = report["companies"][0]
    assert company["company_prospect_status"] == "EXPLICIT_SERVICE_BUYER_RESEARCH_CANDIDATE"
    assert company["matched_service_opportunities"] == ["HFT_MARKET_MAKING"]
    assert company["purchase_intent_confirmed"] is False
