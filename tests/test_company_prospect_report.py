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
        "market_gap_assessment": {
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
