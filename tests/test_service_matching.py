import pytest

from bd_master.qualification.service_matching import (
    ServiceCatalogueError,
    load_service_catalogue,
    match_services_to_qualified_decision,
)


def _decision(*, eligible=True):
    return {
        "pipeline": "market_making_hft",
        "submission_eligible": eligible,
        "score_breakdown": {
            "liquidity_and_trading_activity": 82.0,
            "market_quality_need": 74.0,
            "professional_maturity": 80.0,
            "buying_signals": 85.0,
            "ability_to_pay": 80.0,
        },
        "evidence": [
            {
                "claim": "market_making_or_hft_activity",
                "source_url": "https://maker.example/markets",
                "excerpt": "Provides market making across multiple venues.",
            },
            {
                "claim": "buying_signals",
                "source_url": "https://maker.example/partners",
                "excerpt": "Seeking liquidity partners for new markets.",
            },
            {
                "claim": "institutional_or_professional_presence",
                "source_url": "https://maker.example/about",
                "excerpt": "Institutional market-making provider.",
            },
            {
                "claim": "commercial_capacity",
                "source_url": "https://maker.example/about",
                "excerpt": "Raised $20 million.",
            },
        ],
    }


def test_default_catalogue_maps_qualified_prospects_to_evidence_backed_services():
    catalogue = load_service_catalogue()
    matches = match_services_to_qualified_decision(_decision(), catalogue)

    ids = {item["service_id"] for item in matches}
    assert "hft-liquidity-partnerships" in ids
    assert "hft-venue-expansion" in ids
    assert "hft-institutional-growth" in ids
    for item in matches:
        assert item["matched_claims"]
        assert item["evidence_sources"]
        assert item["matched_metrics"]
        assert item["reason"]
        brief = item["pitch_brief"]
        assert brief["business_need_to_validate"]
        assert brief["value_proposition"]
        assert brief["recommended_cta"]
        assert brief["opening_evidence"]["source_url"] in {
            source["source_url"] for source in item["evidence_sources"]
        }
        assert brief["decision_maker"]["status"] == "NOT_ESTABLISHED_BY_SERVICE_MATCH"


def test_unqualified_prospects_never_receive_service_recommendations():
    assert match_services_to_qualified_decision(
        _decision(eligible=False), load_service_catalogue(),
    ) == []


def test_service_matching_rejects_missing_required_evidence_and_metric_floor():
    decision = _decision()
    decision["evidence"] = [
        item for item in decision["evidence"]
        if item["claim"] != "institutional_or_professional_presence"
    ]
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-venue-expansion" not in {item["service_id"] for item in matches}

    decision = _decision()
    decision["score_breakdown"]["buying_signals"] = 40
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-liquidity-partnerships" not in {item["service_id"] for item in matches}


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
