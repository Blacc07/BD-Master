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
        ("hft-market-making", "Head of Trading", "decision_maker"),
        ("hft-market-making", "Chief Technology Officer", "technical_evaluator"),
        ("cex-dex-liquidity-management", "Treasury Manager", "budget_owner"),
        ("cex-dex-liquidity-management", "Liquidity Committee Member", "decision_maker"),
        ("crypto-payment-infrastructure", "Head of Payments", "decision_maker"),
        ("crypto-payment-infrastructure", "Payments Infrastructure Lead", "technical_evaluator"),
    ],
)
def test_service_role_mapping_is_explicit_and_authority_stays_unknown(service, title, category):
    result = classify_service_role(title, service)
    assert result["role_category"] == category
    assert result["decision_authority_status"] == "UNKNOWN"
    assert result["role_status"] == "UNKNOWN"
    assert result["relevance_reason"]


def test_unmapped_role_is_not_promoted_to_decision_maker():
    result = classify_service_role("Community Moderator", "hft-market-making")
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
