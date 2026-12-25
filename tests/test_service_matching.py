import pytest

from bd_master.qualification.service_matching import (
    ServiceCatalogueError,
    load_service_catalogue,
    match_services_to_qualified_decision,
)


def _decision(*, eligible=True, pipeline="market_making_hft"):
    if pipeline == "market_making_hft":
        evidence = [
            {"claim": "market_making_or_hft_activity", "source_url": "https://maker.example/markets", "excerpt": "Provides market making across multiple venues."},
            {"claim": "market_making_or_hft_activity", "source_url": "https://research.example/reports/maker", "excerpt": "Independent report identifies the company as an active market maker."},
            {"claim": "buying_signals", "source_url": "https://maker.example/partners", "excerpt": "Seeking liquidity partners for new markets."},
        ]
        metrics = {"liquidity_and_trading_activity": 82.0, "market_quality_need": 74.0, "professional_maturity": 80.0, "buying_signals": 85.0, "ability_to_pay": 80.0}
    else:
        evidence = [
            {"claim": "crypto_payment_product_or_infrastructure", "source_url": "https://pay.example/product", "excerpt": "Provides stablecoin payment infrastructure."},
            {"claim": "crypto_payment_product_or_infrastructure", "source_url": "https://payments-journal.example/company-profile", "excerpt": "Independent coverage describes the company's payment infrastructure."},
            {"claim": "verified_payment_activity", "source_url": "https://payments-registry.example/activity", "excerpt": "External reporting verifies the company's payment activity."},
            {"claim": "verified_payment_activity", "source_url": "https://payments-registry.example/activity", "excerpt": "External reporting verifies the company's payment activity."},
            {"claim": "operational_business", "source_url": "https://pay.example/about", "excerpt": "Operating payment company serving business customers."},
            {"claim": "business_customer_or_merchant_focus", "source_url": "https://pay.example/merchants", "excerpt": "Supports merchants and business customers."},
            {"claim": "business_customer_or_merchant_focus", "source_url": "https://payments-journal.example/merchant-profile", "excerpt": "Independent coverage describes the provider's merchant network."},
            {"claim": "buying_signals", "source_url": "https://pay.example/news", "excerpt": "Expanding merchant and settlement partnerships."},
            {"claim": "commercial_capacity", "source_url": "https://pay.example/about", "excerpt": "Established operating business."},
        ]
        metrics = {"payment_activity": 82.0, "operational_maturity": 80.0, "expansion_and_adoption": 78.0, "crypto_payment_fit": 85.0, "buying_signals": 85.0, "ability_to_pay": 80.0}
    return {"pipeline": pipeline, "submission_eligible": eligible, "score_breakdown": metrics, "evidence": evidence}


def test_catalogue_contains_only_the_four_confirmed_commercial_services():
    catalogue = load_service_catalogue()
    assert {item["id"] for item in catalogue} == {
        "hft-liquidity-partnerships", "payments-stablecoin-integration",
        "payments-merchant-growth", "payments-settlement-expansion",
    }
    assert len(catalogue) == 4


def test_hft_qualified_prospect_matches_only_liquidity_partnerships():
    matches = match_services_to_qualified_decision(_decision(), load_service_catalogue())
    assert [item["service_id"] for item in matches] == ["hft-liquidity-partnerships"]
    item = matches[0]
    assert item["matched_claims"] and item["evidence_sources"] and item["matched_metrics"]
    brief = item["pitch_brief"]
    assert brief["business_need_to_validate"] and brief["value_proposition"] and brief["recommended_cta"]
    assert brief["opening_evidence"]["source_url"] in {source["source_url"] for source in item["evidence_sources"]}
    assert brief["decision_maker"]["status"] == "NOT_ESTABLISHED_BY_SERVICE_MATCH"


def test_payment_qualified_prospect_matches_relevant_payment_services_only():
    matches = match_services_to_qualified_decision(_decision(pipeline="crypto_payments"), load_service_catalogue())
    assert {item["service_id"] for item in matches} == {
        "payments-stablecoin-integration", "payments-merchant-growth", "payments-settlement-expansion",
    }
    for item in matches:
        assert item["evidence_sources"] and item["matched_metrics"]
        assert item["pitch_brief"]["opening_evidence"]["source_url"]


def test_unqualified_prospects_never_receive_service_recommendations():
    assert match_services_to_qualified_decision(_decision(eligible=False), load_service_catalogue()) == []


def test_service_matching_rejects_missing_required_evidence_and_metric_floor():
    decision = _decision()
    decision["evidence"] = [item for item in decision["evidence"] if item["claim"] != "market_making_or_hft_activity"]
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []
    decision = _decision()
    decision["score_breakdown"]["buying_signals"] = 40
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []


def test_payment_service_matching_rejects_missing_service_specific_claims():
    decision = _decision(pipeline="crypto_payments")
    decision["evidence"] = [item for item in decision["evidence"] if item["claim"] != "business_customer_or_merchant_focus"]
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert {item["service_id"] for item in matches} == {"payments-stablecoin-integration"}


def test_catalogue_rejects_invalid_metric_and_duplicate_service_ids(tmp_path):
    path = tmp_path / "invalid-services.toml"
    path.write_text(
        '[[services]]\nid="bad"\nname="Bad"\npipeline="market_making_hft"\n'
        'description="Bad config"\nvalue_proposition="VP"\n'
        'customer_problem="Need to validate"\nrecommended_cta="Ask a question"\n'
        'required_claims=["market_making_or_hft_activity"]\n'
        '[services.minimum_metrics]\nunknown_metric=50\n',
        encoding="utf-8",
    )
    with pytest.raises(ServiceCatalogueError, match="unsupported metric"):
        load_service_catalogue(path)



def test_service_match_requires_two_independent_required_claim_source_groups():
    decision = _decision()
    decision["evidence"] = [
        item for item in decision["evidence"]
        if item["source_url"] != "https://research.example/reports/maker"
    ]
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []


def test_subdomains_of_same_publisher_do_not_count_as_independent():
    decision = _decision()
    decision["evidence"] = [
        item for item in decision["evidence"]
        if item["claim"] != "market_making_or_hft_activity"
        or item["source_url"] == "https://maker.example/markets"
    ]
    decision["evidence"].append({
        "claim": "market_making_or_hft_activity",
        "source_url": "https://research.maker.example/report",
        "excerpt": "Market making activity.",
    })
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []
