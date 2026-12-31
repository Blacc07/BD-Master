from datetime import datetime, timedelta, timezone

import pytest

from bd_master.qualification.first_party_verification import verify_first_party_page


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def _company():
    return {"company_id": "co_1", "name": "Example Market Makers", "website": "https://example.com"}


def _page(text, *, url="https://example.com/about", title="Example Market Makers", retrieved=None):
    return {
        "source_url": url,
        "page_title": title,
        "text": text,
        "retrieved_at": (retrieved or NOW - timedelta(days=1)).isoformat(),
    }


def test_verifies_exact_identity_and_direct_hft_disclosure():
    result = verify_first_party_page(
        _company(),
        _page("Example Market Makers provides liquidity and serves institutional clients."),
        "market_making_hft",
        as_of=NOW,
    )
    assert result["status"] == "SOURCE_AND_IDENTITY_VERIFIED"
    claims = {item["claim"] for item in result["verified_claims"]}
    assert claims == {
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_making_activity",
        "institutional_or_professional_presence",
    }
    assert result["commercial_metrics"] == {}
    assert result["qualification_usable"] is False


def test_extracts_only_explicit_binance_symbol_attribution():
    result = verify_first_party_page(
        _company(),
        _page(
            "Example Market Makers provides liquidity. "
            "Our Binance spot trading symbol is ABCUSDT."
        ),
        "market_making_hft",
        as_of=NOW,
    )
    attribution = next(
        item for item in result["verified_claims"]
        if item["claim"] == "company_exchange_symbol_attribution"
    )
    assert attribution["exchange"] == "Binance"
    assert attribution["symbol"] == "ABCUSDT"
    assert "ABCUSDT" in attribution["excerpt"]
    assert result["qualification_usable"] is False
    assert result["commercial_metrics"] == {}


def test_does_not_infer_binance_symbol_from_unlabelled_ticker_or_exchange_mention():
    result = verify_first_party_page(
        _company(),
        _page(
            "Example Market Makers discusses Binance and mentions ABCUSDT "
            "in an unrelated market commentary."
        ),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "company_exchange_symbol_attribution" not in claims


def test_verifies_explicit_crypto_payment_disclosures_only():
    result = verify_first_party_page(
        {"company_id": "co_2", "name": "Example Pay", "website": "https://pay.example"},
        _page(
            "Example Pay is a crypto payment gateway for merchants and business customers.",
            url="https://pay.example/products",
            title="Example Pay",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "crypto_payment_product_or_infrastructure" in claims
    assert "business_customer_or_merchant_focus" in claims
    assert result["commercial_metrics"] == {}


def test_rejects_lookalike_domain():
    with pytest.raises(ValueError, match="recorded official domain"):
        verify_first_party_page(
            _company(),
            _page("Example Market Makers provides liquidity.", url="https://example.com.attacker.test/page"),
            "market_making_hft",
            as_of=NOW,
        )


def test_requires_exact_company_identity():
    result = verify_first_party_page(
        _company(),
        _page("A different firm provides liquidity.", title="Liquidity services"),
        "market_making_hft",
        as_of=NOW,
    )
    assert result["status"] == "IDENTITY_NOT_ESTABLISHED"
    assert result["verified_claims"] == []


def test_stale_page_is_not_verified():
    result = verify_first_party_page(
        _company(),
        _page("Example Market Makers provides liquidity.", retrieved=NOW - timedelta(days=91)),
        "market_making_hft",
        as_of=NOW,
    )
    assert result["status"] == "STALE"
    assert result["verified_claims"] == []


def test_negated_activity_phrase_is_not_a_verified_claim():
    result = verify_first_party_page(
        _company(),
        _page("Example Market Makers does not provide liquidity."),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "company_identity_and_first_party_presence" in claims
    assert "market_making_or_hft_activity" not in claims


def test_rejects_nonstandard_port_and_naive_timestamp():
    with pytest.raises(ValueError, match="standard-port HTTPS"):
        verify_first_party_page(
            _company(),
            _page("Example Market Makers provides liquidity.", url="https://example.com:8443/about"),
            "market_making_hft",
            as_of=NOW,
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        verify_first_party_page(
            _company(),
            _page("Example Market Makers provides liquidity.", retrieved=datetime(2026, 12, 23, 10, 0)),
            "market_making_hft",
            as_of=NOW,
        )


def test_future_observation_and_unsupported_pipeline_fail_closed():
    with pytest.raises(ValueError, match="future"):
        verify_first_party_page(
            _company(),
            _page("Example Market Makers provides liquidity.", retrieved=NOW + timedelta(minutes=10)),
            "market_making_hft",
            as_of=NOW,
        )
    with pytest.raises(ValueError, match="Unsupported pipeline"):
        verify_first_party_page(_company(), _page("Example Market Makers."), "other", as_of=NOW)



def test_extracts_hft_commercial_capacity_market_quality_and_buying_signals():
    result = verify_first_party_page(
        _company(),
        _page(
            "Example Market Makers provides market making, improves order book depth, "
            "is seeking liquidity partners for new trading pairs, and raised $25 million."
        ),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert {
        "market_making_or_hft_activity",
        "market_quality_need",
        "buying_signals",
        "commercial_capacity",
    }.issubset(claims)


def test_extracts_crypto_payment_commercial_capacity_only_from_explicit_claim():
    result = verify_first_party_page(
        {"company_id": "co_3", "name": "Example Pay", "website": "https://pay.example"},
        _page(
            "Example Pay is a crypto payment gateway for merchants and business customers. "
            "It processed $12 million in payment volume.",
            url="https://pay.example",
            title="Example Pay",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "commercial_capacity" in claims


def _hft_decision_payload(*, independent=False):
    from bd_master.qualification.decision import evaluate_candidate

    official = "https://example.com/about"
    evidence = [
        {"claim": "company_identity_and_first_party_presence", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Example Market Makers", "source_reliability": 0.75},
        {"claim": "market_making_or_hft_activity", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Provides market making.", "source_reliability": 0.75},
        {"claim": "hft_activity", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Runs high-frequency trading strategies.", "source_reliability": 0.75},
        {"claim": "market_quality_need", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Improves order book depth.", "source_reliability": 0.75},
        {"claim": "institutional_or_professional_presence", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Serves institutional clients.", "source_reliability": 0.75},
        {"claim": "buying_signals", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Seeking an external market-making provider.", "source_reliability": 0.75},
        {"claim": "external_buying_mandate", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Seeking an external market-making provider.", "source_reliability": 0.75},
        {"claim": "commercial_capacity", "source_name": "Official site",
         "source_url": official, "observed_at": "2026-12-23T10:00:00+00:00",
         "excerpt": "Raised $25 million.", "source_reliability": 0.75},
    ]
    if independent:
        evidence.extend([
            {"claim": "company_exchange_account_control", "source_name": "Exchange registry",
             "source_url": "https://exchange-registry.test/company/1",
             "observed_at": "2026-12-23T10:00:00+00:00",
             "excerpt": "Exchange registry identifies the company's controlled account.",
             "source_reliability": 0.9},
            {"claim": "verified_company_trading_activity", "source_name": "Regulator filing",
             "source_url": "https://regulator.test/filings/1",
             "observed_at": "2026-12-23T10:00:00+00:00",
             "excerpt": "Regulatory filing confirms the company's trading activity.",
             "source_reliability": 0.9},
        ])
    metric_claims = {
        "liquidity_and_trading_activity": "market_making_or_hft_activity",
        "market_quality_need": "market_quality_need",
        "professional_maturity": "institutional_or_professional_presence",
        "buying_signals": "buying_signals",
        "ability_to_pay": "commercial_capacity",
    }
    payload = {
        "pipeline": "market_making_hft",
        "identity_status": "VERIFIED",
        "company_website": "https://example.com",
        "hard_checks": {
            "token_or_entity_identity_verified": "PASS",
            "active_market_activity": "PASS",
            "professional_market_presence": "PASS",
            "commercial_capacity": "PASS",
        },
        "evidence": evidence,
        "commercial_metrics": {
            name: {
                "value": 80,
                "source_url": official,
                "observed_at": "2026-12-23T10:00:00+00:00",
                "method": "Reviewed explicit claim rubric.",
            }
            for name in metric_claims
        },
    }
    return evaluate_candidate(payload, as_of=NOW)


def test_first_party_hft_disclosures_cannot_qualify_without_independent_account_and_activity_evidence():
    decision = _hft_decision_payload()

    assert decision.status == "MONITOR"
    assert decision.submission_eligible is False
    assert any("separate external evidence" in reason for reason in decision.reasons)


def test_hft_requires_account_control_and_trading_activity_from_distinct_external_sources():
    decision = _hft_decision_payload(independent=True)

    assert decision.status == "QUALIFIED_HIGH"
    assert decision.submission_eligible is True


def test_verifies_explicit_crypto_payment_integration_intent_for_buyer_qualification():
    result = verify_first_party_page(
        {"company_id": "co_4", "name": "Example Commerce", "website": "https://commerce.example"},
        _page(
            "Example Commerce is an e-commerce marketplace currently serving merchants. "
            "We plan to integrate stablecoin payments at checkout.",
            url="https://commerce.example/about",
            title="Example Commerce",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "crypto_payment_integration_intent" in claims
    assert "business_customer_or_merchant_focus" in claims
    assert "crypto_payment_product_or_infrastructure" not in claims


def test_verifies_explicit_hft_and_low_latency_activity_and_hiring_signals():
    result = verify_first_party_page(
        {"company_id": "co-hft", "name": "Example Quant Trading", "website": "https://quant.example"},
        _page(
            "Example Quant Trading operates high-frequency trading strategies and is hiring low-latency engineers.",
            url="https://quant.example/careers",
            title="Example Quant Trading",
        ),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "market_making_or_hft_activity" in claims
    assert "buying_signals" in claims


def test_current_crypto_acceptance_is_not_misclassified_as_integration_intent():
    result = verify_first_party_page(
        {"company_id": "co_3", "name": "Example Commerce", "website": "https://commerce.example"},
        _page(
            "Example Commerce currently accepts cryptocurrency payments at checkout for merchants.",
            url="https://commerce.example/payments",
            title="Example Commerce Payments",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "crypto_payment_integration_intent" not in claims
    assert "business_customer_or_merchant_focus" in claims


def test_extracts_hft_activity_as_a_distinct_reviewed_claim():
    result = verify_first_party_page(
        {"company_id": "co_hft", "name": "Example Quant Firm", "website": "https://quant.example"},
        _page("Example Quant Firm operates high-frequency trading and low-latency trading systems.", url="https://quant.example/about", title="Example Quant Firm"),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "hft_activity" in claims
    assert "market_making_activity" not in claims


def test_company_name_or_page_title_does_not_prove_market_making_activity():
    result = verify_first_party_page(
        _company(),
        _page(
            "We are a software research company building analytics tools.",
            title="Example Market Makers",
        ),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "company_identity_and_first_party_presence" in claims
    assert "market_making_activity" not in claims
    assert "market_making_or_hft_activity" not in claims


def test_explicit_external_market_making_procurement_is_separate_from_generic_buying_signals():
    result = verify_first_party_page(
        _company(),
        _page("Example Market Makers invites proposals from external market-making providers for a new exchange liquidity mandate."),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "external_buying_mandate" in claims


def test_hiring_and_token_launch_are_not_external_buying_mandates():
    result = verify_first_party_page(
        _company(),
        _page("Example Market Makers is hiring low-latency engineers and preparing a token launch."),
        "market_making_hft",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "buying_signals" in claims
    assert "external_buying_mandate" not in claims


def test_explicit_crypto_payment_vendor_procurement_is_detected():
    result = verify_first_party_page(
        {"company_id": "co_2", "name": "Example Merchant Group", "website": "https://merchant.example"},
        _page(
            "Example Merchant Group is seeking an external stablecoin payment processor for merchant checkout.",
            url="https://merchant.example/procurement",
            title="Example Merchant Group procurement",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "external_buying_mandate" in claims


def test_vendor_marketing_is_not_a_buyer_mandate():
    result = verify_first_party_page(
        {"company_id": "co_3", "name": "Example Payments", "website": "https://payments.example"},
        _page(
            "Example Payments offers crypto payment gateway infrastructure to merchants.",
            url="https://payments.example/product",
            title="Example Payments products",
        ),
        "crypto_payments",
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "crypto_payment_product_or_infrastructure" in claims
    assert "external_buying_mandate" not in claims

@pytest.mark.parametrize(
    ("company", "pipeline", "statement"),
    [
        (
            _company(), "market_making_hft",
            "Example Market Makers is seeking an external market maker for our exchange.",
        ),
        (
            {"company_id": "co-pay", "name": "Example Pay", "website": "https://pay.example"},
            "crypto_payments",
            "Example Pay is seeking an external stablecoin payment processor for merchant checkout.",
        ),
    ],
)
def test_first_party_verification_extracts_explicit_external_buyer_mandates(company, pipeline, statement):
    result = verify_first_party_page(
        company,
        _page(statement, url=company["website"] + "/procurement"),
        pipeline,
        as_of=NOW,
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "external_buying_mandate" in claims
