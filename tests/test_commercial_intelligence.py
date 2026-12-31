import pytest

from bd_master.research.commercial_intelligence import (
    SIGNAL_TYPES,
    build_research_queries,
    candidate_id,
    classify_provider_status,
    classify_service_role,
    validate_source_url,
)


@pytest.mark.parametrize(
    ("service", "title", "category"),
    [
        ("hft", "Head of Trading", "decision_maker"),
        ("hft", "Chief Technology Officer", "technical_evaluator"),
        ("cex_dex_liquidity", "Treasury Manager", "budget_owner"),
        ("cex_dex_liquidity", "Liquidity Committee Member", "decision_maker"),
        ("crypto_payments_integration", "Head of Payments", "decision_maker"),
        ("crypto_payments_integration", "Payments Infrastructure Lead", "technical_evaluator"),
    ],
)
def test_service_role_mapping_is_explicit_and_authority_stays_unknown(service, title, category):
    result = classify_service_role(title, service)
    assert result["role_category"] == category
    assert result["decision_authority_status"] == "UNKNOWN"
    assert result["role_status"] == "UNKNOWN"
    assert result["relevance_reason"]


def test_unmapped_role_is_not_promoted_to_decision_maker():
    result = classify_service_role("Community Contributor", "hft")
    assert result["role_category"] == "influencer"
    assert result["decision_authority_status"] == "UNKNOWN"


def test_provider_status_does_not_automatically_exclude_incremental_opportunity():
    active = classify_provider_status("PROVIDER_CONFIRMED_ACTIVE")
    former = classify_provider_status("PROVIDER_CONFIRMED_FORMER")
    assert active["new_business_disposition"] == "CHECK_INCREMENTAL_SCOPE"
    assert former["new_business_disposition"] == "POTENTIAL_REPLACEMENT_OR_EXPANSION"
    assert active["qualification_effect"] == "NONE"


def test_activity_research_queries_are_service_specific_and_domain_scoped():
    queries = build_research_queries("Example Protocol", "crypto-payment-infrastructure", "example.org")
    assert any('"merchant checkout"' in query for query in queries)
    assert any("site:example.org" in query for query in queries)
    assert not any("RFP" in query or "tender" in query for query in queries)


def test_market_making_queries_focus_on_market_activity_not_vendor_procurement():
    queries = build_research_queries("Example Protocol", "hft-market-making")
    assert any('"market making"' in query for query in queries)
    assert any('"order book"' in query for query in queries)
    assert not any("RFP" in query or "external provider" in query for query in queries)


def test_candidate_id_is_stable_and_case_insensitive():
    assert candidate_id("Ada", "Example") == candidate_id("ada", "example")


def test_hft_and_market_making_have_distinct_role_dictionaries():
    hft = classify_service_role("Head of Trading", "hft")
    market_making = classify_service_role("Head of Token Operations", "market_making")
    assert hft["role_category"] == "decision_maker"
    assert market_making["role_category"] == "decision_maker"
    assert classify_service_role("Head of Token Operations", "hft")["role_category"] == "unknown"
    assert classify_service_role("Head of Trading", "market_making")["role_category"] == "unknown"


def test_activity_signal_types_exclude_procurement_and_buyer_intent():
    assert "MARKET_QUALITY_OBSERVATION" in SIGNAL_TYPES
    assert "PAYMENT_PLATFORM_ACTIVITY" in SIGNAL_TYPES
    assert "PROCUREMENT" not in SIGNAL_TYPES
    assert "EXTERNAL_PARTNER_REQUEST" not in SIGNAL_TYPES


def test_source_url_requires_standard_port_https():
    assert validate_source_url("https://example.org/team") == "https://example.org/team"
    with pytest.raises(ValueError, match="HTTPS"):
        validate_source_url("http://example.org/team")
