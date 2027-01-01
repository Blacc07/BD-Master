from bd_master.qualification.decision import evaluate_candidate


def evidence(url="https://company.example/about", reliability=0.95,
             claim="company_identity_and_first_party_presence"):
    return {
        "source_name": "Official company website",
        "source_url": url,
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "Exact source excerpt captured from the page.",
        "source_reliability": reliability,
        "claim": claim,
    }


def metric(value, url="https://company.example/about"):
    return {
        "value": value,
        "source_url": url,
        "observed_at": "2026-12-22T10:00:00+00:00",
        "method": "Normalized 30-day metric mapped to a 0-100 internal scale",
    }


def valid_hft(**overrides):
    payload = {
        "pipeline": "market_making_hft",
        "company_website": "https://company.example",
        "identity_status": "VERIFIED",
        "hard_checks": {
            "token_or_entity_identity_verified": "PASS",
            "active_market_activity": "PASS",
            "professional_market_presence": "PASS",
            "commercial_capacity": "PASS",
        },
        "commercial_metrics": {
            "liquidity_and_trading_activity": metric(90, "https://company.example/markets"),
            "market_quality_need": metric(80, "https://company.example/markets"),
            "professional_maturity": metric(80, "https://regulator.example/registry"),
            "market_expansion_activity": metric(85, "https://company.example/markets"),
            "ability_to_pay": metric(80, "https://regulator.example/capacity"),
        },
        "evidence": [
            evidence(claim="company_identity_and_first_party_presence"),
            evidence("https://company.example/markets", claim="market_making_or_hft_activity"),
            evidence("https://company.example/markets", claim="market_quality_need"),
            evidence("https://company.example/trading", claim="hft_activity"),
            evidence("https://regulator.example/registry", 0.95,
                     "institutional_or_professional_presence"),
            evidence("https://regulator.example/capacity", 0.95,
                     "commercial_capacity"),
            evidence("https://company.example/markets", claim="market_expansion_activity"),
            evidence("https://exchange-registry.example/accounts/company", 0.95, "company_exchange_account_control"),
            evidence("https://regulator.example/filings/trading", 0.95, "verified_company_trading_activity"),
        ],
    }
    payload.update(overrides)
    return payload


def test_qualified_high_requires_identity_gates_confidence_and_score():
    result = evaluate_candidate(valid_hft())
    assert result.status == "QUALIFIED_HIGH"
    assert result.submission_eligible is True
    assert result.evidence_confidence >= 75
    assert result.opportunity_score >= 75


def test_unknown_identity_is_excluded_not_rejected():
    result = evaluate_candidate(valid_hft(identity_status="UNKNOWN"))
    assert result.status == "EXCLUDE"
    assert result.submission_eligible is False


def test_definitive_hard_failure_rejects():
    payload = valid_hft()
    payload["hard_checks"]["active_market_activity"] = {"status": "FAIL", "definitive": True}
    result = evaluate_candidate(payload)
    assert result.status == "REJECTED"


def test_unconfirmed_failure_is_monitor_not_rejected():
    payload = valid_hft()
    payload["hard_checks"]["active_market_activity"] = {"status": "FAIL", "definitive": False}
    result = evaluate_candidate(payload)
    assert result.status == "MONITOR"


def test_temporary_source_failure_retries_then_excludes():
    assert evaluate_candidate(valid_hft(unavailable_sources=["market data API"])).status == "RETRY"
    result = evaluate_candidate(valid_hft(unavailable_sources=["market data API"], retry_count=3))
    assert result.status == "EXCLUDE"


def test_missing_mandatory_check_never_passes():
    payload = valid_hft()
    del payload["hard_checks"]["commercial_capacity"]
    assert evaluate_candidate(payload).status == "EXCLUDE"


def test_commercial_score_does_not_override_low_confidence():
    payload = valid_hft(evidence=[
        evidence(reliability=0.2, claim="company_identity_and_first_party_presence"),
        evidence("https://company.example/markets", 0.2, "market_making_or_hft_activity"),
        evidence("https://company.example/markets", 0.2, "market_quality_need"),
        evidence("https://regulator.example/registry", 0.2, "institutional_or_professional_presence"),
        evidence("https://regulator.example/capacity", 0.2, "commercial_capacity"),
        evidence("https://company.example/markets", 0.2, "market_expansion_activity"),
    ])
    result = evaluate_candidate(payload)
    assert result.opportunity_score > 75
    assert result.status == "EXCLUDE"


def test_missing_metrics_monitor_without_fabricating_score():
    result = evaluate_candidate(valid_hft(commercial_metrics={}))
    assert result.opportunity_score == 0
    assert result.status == "MONITOR"


def test_payment_pipeline_uses_separate_metric_model():
    payload = {
        "pipeline": "crypto_payments",
        "company_website": "https://company.example",
        "identity_status": "VERIFIED",
        "hard_checks": {
            "operational_business": "PASS",
            "genuine_payment_use_case": "PASS",
            "business_customer_or_merchant_focus": "PASS",
            "commercial_capacity": "PASS",
        },
        "commercial_metrics": {
            "operational_maturity": metric(70, "https://registry.example/company"),
            "payment_activity": metric(65, "https://registry.example/company"),
            "expansion_and_adoption": metric(70, "https://registry.example/company"),
            "crypto_payment_fit": metric(70, "https://registry.example/company"),
            "ability_to_pay": metric(65, "https://registry.example/company"),
        },
        "evidence": [
            evidence(claim="company_identity_and_first_party_presence"),
            evidence("https://registry.example/company", claim="operational_business"),
            evidence("https://registry.example/company", claim="payment_platform_or_checkout_activity"),
            evidence("https://registry.example/company", claim="business_customer_or_merchant_focus"),
            evidence("https://registry.example/company", claim="commercial_capacity"),
            evidence("https://payments-registry.example/activity", claim="verified_payment_activity"),
        ],
    }
    payload["commercial_metrics"]["payment_activity"] = metric(
        65, "https://payments-registry.example/activity",
    )
    assert evaluate_candidate(payload).status == "QUALIFIED_MEDIUM"



def test_invalid_metric_range_is_rejected():
    payload = valid_hft()
    payload["commercial_metrics"]["ability_to_pay"]["value"] = 120
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "from 0 to 100" in str(exc)
    else:
        raise AssertionError("Expected invalid score to raise ValueError")


def test_metric_without_recorded_evidence_is_rejected():
    payload = valid_hft()
    payload["commercial_metrics"]["ability_to_pay"]["source_url"] = "https://unrecorded.example/metric"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "recorded HTTPS evidence source" in str(exc)
    else:
        raise AssertionError("Expected missing metric provenance to raise ValueError")


def test_unconfirmed_invalid_identity_is_excluded_not_rejected():
    result = evaluate_candidate(valid_hft(identity_status="INVALID"))
    assert result.status == "EXCLUDE"


def test_definitively_invalid_identity_is_rejected():
    result = evaluate_candidate(valid_hft(
        identity_status="INVALID",
        identity_invalid_definitive=True,
    ))
    assert result.status == "REJECTED"



def _use_metric_source(payload, source_url=None):
    if not any(item["claim"] == "market_quality_need" for item in payload["evidence"]):
        company_url = payload.get("company_website") or "https://company.example"
        host = company_url.removeprefix("https://").removeprefix("http://").split("/")[0]
        payload["evidence"].append(evidence(
            f"https://{host}/markets", 0.95, "market_quality_need",
        ))
    claim_sources = {
        claim: next(item["source_url"] for item in payload["evidence"] if item["claim"] == claim)
        for claim in {
            "market_making_or_hft_activity",
            "institutional_or_professional_presence",
            "market_expansion_activity",
            "commercial_capacity",
        }
    }
    payload["commercial_metrics"]["liquidity_and_trading_activity"]["source_url"] = claim_sources["market_making_or_hft_activity"]
    # Source-independence fixtures intentionally omit market-quality evidence.
    payload["commercial_metrics"].pop("market_quality_need", None)
    payload["commercial_metrics"]["professional_maturity"]["source_url"] = claim_sources["institutional_or_professional_presence"]
    payload["commercial_metrics"]["market_expansion_activity"]["source_url"] = claim_sources["market_expansion_activity"]
    payload["commercial_metrics"]["ability_to_pay"]["source_url"] = claim_sources["commercial_capacity"]
    return payload


def test_subdomains_of_one_organisation_do_not_count_as_independent_sources():
    payload = valid_hft(evidence=[
        evidence("https://www.company.example/about", 0.95, "company_identity_and_first_party_presence"),
        evidence("https://blog.company.example/news", 0.95, "market_making_or_hft_activity"),
        evidence("https://research.company.example/report", 0.95, "institutional_or_professional_presence"),
        evidence("https://www.company.example/capacity", 0.95, "commercial_capacity"),
        evidence("https://www.company.example/markets", 0.95, "market_expansion_activity"),
    ])
    payload = _use_metric_source(payload, "https://www.company.example/about")
    result = evaluate_candidate(payload)
    assert result.confidence_breakdown["source_independence"] == 50.0
    assert result.evidence_confidence == 87.25


def test_distinct_registrable_domains_count_as_independent_sources():
    payload = valid_hft(evidence=[
        evidence("https://www.company.example/about", 0.95, "company_identity_and_first_party_presence"),
        evidence("https://www.company.example/activity", 0.95, "market_making_or_hft_activity"),
        evidence("https://registry.example/company", 0.95, "institutional_or_professional_presence"),
        evidence("https://registry.example/capacity", 0.95, "commercial_capacity"),
        evidence("https://www.company.example/markets", 0.95, "market_expansion_activity"),
    ])
    payload = _use_metric_source(payload, "https://www.company.example/about")
    result = evaluate_candidate(payload)
    assert result.confidence_breakdown["source_independence"] == 100.0


def test_compound_public_suffix_subdomains_are_grouped_together():
    payload = valid_hft(evidence=[
        evidence("https://news.example.co.uk/about", 0.95, "company_identity_and_first_party_presence"),
        evidence("https://www.example.co.uk/activity", 0.95, "market_making_or_hft_activity"),
        evidence("https://research.example.co.uk/reports", 0.95, "institutional_or_professional_presence"),
        evidence("https://www.example.co.uk/capacity", 0.95, "commercial_capacity"),
        evidence("https://news.example.co.uk/markets", 0.95, "market_expansion_activity"),
    ], company_website="https://example.co.uk")
    payload = _use_metric_source(payload, "https://news.example.co.uk/about")
    result = evaluate_candidate(payload)
    assert result.confidence_breakdown["source_independence"] == 50.0


def test_shared_hosting_platform_tenants_do_not_count_as_independent_sources():
    payload = valid_hft(evidence=[
        evidence("https://alpha.github.io/profile", 0.95, "company_identity_and_first_party_presence"),
        evidence("https://beta.github.io/activity", 0.95, "market_making_or_hft_activity"),
        evidence("https://beta.github.io/professional", 0.95, "institutional_or_professional_presence"),
        evidence("https://alpha.github.io/capacity", 0.95, "commercial_capacity"),
        evidence("https://alpha.github.io/markets", 0.95, "market_expansion_activity"),
    ], company_website="https://alpha.github.io")
    payload = _use_metric_source(payload, "https://alpha.github.io/profile")
    result = evaluate_candidate(payload)
    assert result.confidence_breakdown["source_independence"] == 50.0


from datetime import datetime, timezone


def test_hard_gate_cannot_pass_without_matching_reviewed_claim():
    payload = valid_hft()
    payload["evidence"] = [
        item for item in payload["evidence"]
        if item["claim"] != "market_making_or_hft_activity"
    ]
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "cannot PASS without reviewed evidence" in str(exc)
    else:
        raise AssertionError("A hard gate passed without claim-specific evidence")


def test_verified_identity_requires_recorded_official_domain_evidence():
    payload = valid_hft(company_website="https://lookalike.example")
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "recorded official HTTPS domain" in str(exc)
    else:
        raise AssertionError("Identity was verified from a different domain")


def test_naive_evidence_timestamp_is_rejected():
    payload = valid_hft()
    payload["evidence"][0]["observed_at"] = "2026-12-22T10:00:00"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "include a timezone" in str(exc)
    else:
        raise AssertionError("Timezone-naive evidence was accepted")


def test_future_evidence_timestamp_is_rejected():
    payload = valid_hft()
    payload["evidence"][0]["observed_at"] = "2099-01-01T10:00:00+00:00"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "is in the future" in str(exc)
    else:
        raise AssertionError("Future-dated evidence was accepted")


def test_stale_claim_specific_evidence_is_rejected():
    payload = valid_hft()
    payload["evidence"][1]["observed_at"] = "2026-09-01T10:00:00+00:00"
    try:
        evaluate_candidate(
            payload, as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
    except ValueError as exc:
        assert "exceeds the maximum age" in str(exc)
    else:
        raise AssertionError("Stale market activity evidence was accepted")


def test_stale_commercial_metric_is_rejected_by_decision_engine():
    payload = valid_hft()
    payload["commercial_metrics"]["ability_to_pay"]["observed_at"] = "2026-08-01T10:00:00+00:00"
    try:
        evaluate_candidate(
            payload, as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
    except ValueError as exc:
        assert "90-day freshness limit" in str(exc)
    else:
        raise AssertionError("Stale commercial metric was accepted")


def test_future_commercial_metric_is_rejected_by_decision_engine():
    payload = valid_hft()
    payload["commercial_metrics"]["ability_to_pay"]["observed_at"] = "2099-01-01T10:00:00+00:00"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "is in the future" in str(exc)
    else:
        raise AssertionError("Future commercial metric was accepted")


def test_nonstandard_port_evidence_is_rejected_by_decision_engine():
    payload = valid_hft()
    payload["evidence"][0]["source_url"] = "https://company.example:8443/about"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "standard-port HTTPS" in str(exc)
    else:
        raise AssertionError("Nonstandard HTTPS port was accepted")



def test_metric_cannot_use_evidence_for_an_unrelated_claim():
    payload = valid_hft()
    payload["commercial_metrics"]["ability_to_pay"]["source_url"] = "https://company.example/about"
    try:
        evaluate_candidate(payload)
    except ValueError as exc:
        assert "reviewed evidence for claim(s): commercial_capacity" in str(exc)
    else:
        raise AssertionError("Ability-to-pay metric used identity-only evidence")


def test_market_activity_can_qualify_without_procurement_evidence():
    result = evaluate_candidate(valid_hft())
    assert result.status == "QUALIFIED_HIGH"
    assert result.submission_eligible is True

def test_cex_dex_liquidity_activity_can_satisfy_market_activity_gate_without_hft_claim():
    payload = valid_hft()
    payload["evidence"] = [
        item for item in payload["evidence"] if item["claim"] not in {
            "market_making_or_hft_activity", "hft_activity",
        }
    ]
    payload["evidence"].append(
        evidence("https://company.example/liquidity", claim="cex_dex_liquidity_management")
    )
    payload["commercial_metrics"]["liquidity_and_trading_activity"]["source_url"] = "https://company.example/liquidity"
    payload["commercial_metrics"].pop("market_quality_need", None)
    result = evaluate_candidate(payload)
    assert result.status in {"QUALIFIED_HIGH", "QUALIFIED_MEDIUM"}
    assert result.submission_eligible is True
