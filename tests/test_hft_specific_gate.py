from bd_master.qualification.decision import evaluate_candidate


def _evidence(claim, url, excerpt):
    return {
        "source_name": "Reviewed source",
        "source_url": url,
        "observed_at": "2026-12-30T10:00:00+00:00",
        "excerpt": excerpt,
        "source_reliability": 0.95,
        "claim": claim,
    }


def _payload(*, hft_activity=False):
    evidence = [
        _evidence("company_identity_and_first_party_presence", "https://maker.example/about", "Maker Ltd"),
        _evidence("market_making_or_hft_activity", "https://maker.example/markets", "Provides market liquidity."),
        _evidence("market_making_activity", "https://maker.example/markets", "Provides market making."),
        _evidence("institutional_or_professional_presence", "https://registry.example/entity", "Professional market participant."),
        _evidence("commercial_capacity", "https://registry.example/capacity", "Commercial capacity verified."),
        _evidence("market_expansion_activity", "https://maker.example/markets", "The company is expanding to new CEX and DEX venues."),
        _evidence("market_quality_need", "https://maker.example/markets", "The company reports thin liquidity and wide bid-ask spreads."),
    ]
    if hft_activity:
        evidence.append(_evidence(
            "hft_activity", "https://maker.example/trading",
            "Operates high-frequency trading strategies.",
        ))
    return {
        "pipeline": "market_making_hft",
        "company_website": "https://maker.example",
        "identity_status": "VERIFIED",
        "hard_checks": {
            "token_or_entity_identity_verified": "PASS",
            "active_market_activity": "PASS",
            "professional_market_presence": "PASS",
            "commercial_capacity": "PASS",
        },
        "commercial_metrics": {
            "liquidity_and_trading_activity": {
                "value": 85, "source_url": "https://maker.example/markets",
                "observed_at": "2026-12-30T10:00:00+00:00", "method": "Reviewed rubric",
            },
            "market_quality_need": {
                "value": 85, "source_url": "https://maker.example/markets",
                "observed_at": "2026-12-30T10:00:00+00:00", "method": "Reviewed rubric",
            },
            "professional_maturity": {
                "value": 85, "source_url": "https://registry.example/entity",
                "observed_at": "2026-12-30T10:00:00+00:00", "method": "Reviewed rubric",
            },
            "market_expansion_activity": {
                "value": 85, "source_url": "https://maker.example/markets",
                "observed_at": "2026-12-30T10:00:00+00:00", "method": "Reviewed rubric",
            },
            "ability_to_pay": {
                "value": 85, "source_url": "https://registry.example/capacity",
                "observed_at": "2026-12-30T10:00:00+00:00", "method": "Reviewed rubric",
            },
        },
        "evidence": evidence,
    }


def test_market_making_activity_does_not_require_hft_account_control_evidence():
    decision = evaluate_candidate(_payload(hft_activity=False))
    assert decision.status == "QUALIFIED_HIGH"
    assert decision.submission_eligible is True


def test_hft_activity_still_needs_independent_account_and_trading_evidence():
    decision = evaluate_candidate(_payload(hft_activity=True))
    assert decision.status == "MONITOR"
    assert decision.submission_eligible is False
    assert any("separate external evidence" in reason for reason in decision.reasons)
