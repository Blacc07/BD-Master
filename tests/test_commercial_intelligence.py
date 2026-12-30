import pytest

from bd_master.research.commercial_intelligence import (
    build_procurement_candidate,
    build_research_queries,
    candidate_id,
    classify_procurement_status,
    classify_provider_status,
    classify_service_role,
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


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("OPEN_RFP", "ACTIVE_PROCUREMENT"),
        ("OPEN_TENDER", "ACTIVE_PROCUREMENT"),
        ("ACTIVE_VENDOR_SELECTION", "ACTIVE_PROCUREMENT"),
        ("EXPLICIT_EXTERNAL_PARTNER_SEARCH", "EXPLICIT_NEED"),
        ("MANDATE_AUTHORIZED_CONTINGENT", "MANDATE_AUTHORIZED_CONTINGENT"),
        ("NEED_IDENTIFIED_NO_PROCUREMENT", "STRONG_TRIGGER"),
        ("INFERRED_NEED", "INFERRED_NEED"),
        ("EXISTING_PROVIDER", "EXISTING_PROVIDER"),
        ("PROCUREMENT_CLOSED", "HISTORICAL_NEED"),
        ("PROCUREMENT_CANCELLED", "HISTORICAL_NEED"),
        ("HISTORICAL", "HISTORICAL_NEED"),
    ],
)
def test_procurement_state_maps_to_separate_buying_intent(status, expected):
    result = classify_procurement_status(
        status,
        source_verified=True,
        company_attribution_verified=True,
        service_attribution_verified=True,
    )
    assert result["buying_intent_class"] == expected
    assert result["hard_gate_satisfied"] is False
    assert result["qualification_effect"] in {"REVIEW_REQUIRED", "NONE"}


def test_unverified_procurement_never_becomes_buying_intent():
    result = classify_procurement_status(
        "OPEN_RFP",
        source_verified=True,
        company_attribution_verified=False,
        service_attribution_verified=True,
    )
    assert result["buying_intent_class"] == "UNKNOWN"
    assert result["qualification_effect"] == "NONE"
    assert result["hard_gate_satisfied"] is False


def test_procurement_candidate_preserves_unknown_fields_and_is_unreviewed():
    result = build_procurement_candidate(
        company_id="company-1",
        service_id="cex-dex-liquidity-management",
        title="Call for liquidity monitoring proposals",
        procurement_status="OPEN_RFP",
        source_url="https://forum.example.org/t/rfp/1",
        excerpt="We invite external providers to submit proposals.",
        observed_at="2026-12-30T12:00:00+00:00",
        source_verified=True,
        company_attribution_verified=True,
        service_attribution_verified=True,
    )
    assert result["buying_intent_class"] == "ACTIVE_PROCUREMENT"
    assert result["budget_amount"] is None
    assert result["submission_deadline"] is None
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_effect"] == "NONE"
    assert result["hard_gate_satisfied"] is False


def test_procurement_candidate_rejects_non_https_and_unknown_service():
    kwargs = dict(
        company_id="company-1",
        service_id="hft-market-making",
        title="External market making",
        procurement_status="OPEN_RFP",
        source_url="http://example.org/rfp",
        excerpt="External provider sought.",
        observed_at="2026-12-30T12:00:00+00:00",
    )
    with pytest.raises(ValueError, match="HTTPS"):
        build_procurement_candidate(**kwargs)
    kwargs["source_url"] = "https://example.org/rfp"
    kwargs["service_id"] = "not-a-service"
    with pytest.raises(ValueError, match="service"):
        build_procurement_candidate(**kwargs)


def test_provider_status_does_not_automatically_exclude_company():
    active = classify_provider_status("PROVIDER_CONFIRMED_ACTIVE")
    former = classify_provider_status("PROVIDER_CONFIRMED_FORMER")
    assert active["new_business_disposition"] == "CHECK_INCREMENTAL_SCOPE"
    assert former["new_business_disposition"] == "POTENTIAL_REPLACEMENT_OR_EXPANSION"
    assert active["qualification_effect"] == "NONE"


def test_research_queries_are_service_specific_and_domain_scoped():
    queries = build_research_queries("Example Protocol", "crypto-payment-infrastructure", "example.org")
    assert any('"card issuing partner"' in query for query in queries)
    assert any("site:example.org" in query for query in queries)
    assert not any("market maker" in query for query in queries)


def test_candidate_id_is_stable_and_case_insensitive():
    assert candidate_id("Ada", "Example") == candidate_id("ada", "example")


def test_hft_and_market_making_have_distinct_role_dictionaries():
    hft = classify_service_role("Head of Trading", "hft")
    market_making = classify_service_role("Head of Token Operations", "market_making")
    assert hft["role_category"] == "decision_maker"
    assert market_making["role_category"] == "decision_maker"
    assert classify_service_role("Head of Token Operations", "hft")["role_category"] == "unknown"
    assert classify_service_role("Head of Trading", "market_making")["role_category"] == "unknown"


def test_procurement_candidate_accepts_date_only_publication_and_deadline():
    result = build_procurement_candidate(
        company_id="company-1",
        service_id="hft-market-making",
        title="External execution RFP",
        procurement_status="OPEN_RFP",
        source_url="https://example.org/rfp",
        excerpt="External execution providers may submit proposals.",
        observed_at="2026-12-30T12:00:00+00:00",
        publication_date="2026-12-20",
        submission_deadline="2027-01-15",
    )
    assert result["publication_date"] == "2026-12-20"
    assert result["submission_deadline"] == "2027-01-15"


def test_unverified_company_attribution_suppresses_buyer_entity():
    from bd_master.research.commercial_intelligence import build_procurement_candidate

    candidate = build_procurement_candidate(
        company_id="company-1",
        service_id="crypto-payment-infrastructure",
        title="Payment provider RFP",
        procurement_status="OPEN_RFP",
        source_url="https://forum.example.org/t/42",
        excerpt="External payment processors are invited to submit proposals.",
        observed_at="2026-12-30T12:00:00+00:00",
        buyer_entity="Example DAO",
        source_verified=True,
        company_attribution_verified=False,
        service_attribution_verified=True,
    )
    assert candidate["buyer_entity"] is None
    assert candidate["source_attribution_verified"] is False
    assert candidate["buying_intent_class"] == "UNKNOWN"
    assert candidate["hard_gate_satisfied"] is False


@pytest.mark.parametrize(("title", "service_id", "expected"), [
    ("Head of Trading", "hft-market-making", "decision_maker"),
    ("Foundation Executive Director", "hft-market-making", "decision_maker"),
    ("Head of Liquidity", "cex-dex-liquidity-management", "decision_maker"),
    ("Head of Payments", "crypto-payment-infrastructure", "decision_maker"),
    ("Chief Financial Officer", "crypto-payment-infrastructure", "budget_owner"),
])
def test_role_classifier_accepts_authoritative_service_ids(title, service_id, expected):
    result = classify_service_role(title, service_id)
    assert result["role_category"] == expected
    assert result["decision_authority_status"] == "UNKNOWN"



def test_buying_intent_is_independent_from_service_fit():
    result = classify_procurement_status(
        "OPEN_RFP",
        source_verified=True,
        company_attribution_verified=True,
        service_attribution_verified=False,
        external_provider_required=True,
    )
    assert result["buying_intent_class"] == "ACTIVE_PROCUREMENT"
    assert result["source_attribution_verified"] is True
    assert result["service_attribution_verified"] is False
    assert result["qualification_effect"] == "NONE"
    assert result["hard_gate_satisfied"] is False
