import pytest

from bd_master.qualification.automated_metrics import build_automated_commercial_metrics


def _evidence(claim, excerpt, url="https://company.example/about"):
    return {
        "claim": claim,
        "source_url": url,
        "observed_at": "2026-12-25T10:00:00+00:00",
        "source_reliability": 0.75,
        "excerpt": excerpt,
    }


def test_hft_metrics_are_created_only_from_matching_verified_claims():
    evidence = [
        _evidence("market_making_or_hft_activity", "Provides market-making across multiple exchanges."),
        _evidence("market_quality_need", "Improves order book depth and reduces slippage."),
        _evidence("institutional_or_professional_presence", "Licensed institutional trading provider."),
        _evidence("market_expansion_activity", "Expanding into new trading pairs and additional venues."),
        _evidence("commercial_capacity", "Raised $25 million in Series B funding."),
    ]

    metrics = build_automated_commercial_metrics("market_making_hft", evidence)

    assert set(metrics) == {
        "liquidity_and_trading_activity",
        "market_quality_need",
        "professional_maturity",
        "market_expansion_activity",
        "ability_to_pay",
    }
    assert metrics["liquidity_and_trading_activity"]["value"] == 80.0
    assert metrics["market_quality_need"]["value"] == 40.0
    assert metrics["professional_maturity"]["value"] == 80.0
    assert metrics["ability_to_pay"]["value"] == 80.0
    assert all(item["source_url"].startswith("https://") for item in metrics.values())
    assert all("AUTOMATED_EXPLICIT_CLAIM_RUBRIC_V1" in item["method"] for item in metrics.values())


def test_crypto_payment_metrics_require_their_own_evidence_claims():
    evidence = [
        _evidence("operational_business", "Currently serving business customers."),
        _evidence("payment_platform_or_checkout_activity", "Operates a merchant checkout and payment gateway."),
        _evidence("verified_payment_activity", "Independent payment network report confirms settled merchant transactions.", "https://payments-registry.example/activity"),
        _evidence("business_customer_or_merchant_focus", "Supports 2,500 merchants across multiple countries."),
        _evidence("commercial_capacity", "Processed $12 million in payment volume."),
    ]

    metrics = build_automated_commercial_metrics("crypto_payments", evidence)

    assert set(metrics) == {
        "operational_maturity",
        "payment_activity",
        "expansion_and_adoption",
        "crypto_payment_fit",
        "ability_to_pay",
    }
    assert metrics["expansion_and_adoption"]["value"] == 80.0
    assert metrics["ability_to_pay"]["value"] == 80.0


def test_payment_platform_activity_does_not_create_payment_activity_metric():
    evidence = [
        _evidence("crypto_payment_product_or_infrastructure", "Stablecoin payment API and merchant settlement rails."),
        _evidence("business_customer_or_merchant_focus", "Supports merchants across several countries."),
    ]
    metrics = build_automated_commercial_metrics("crypto_payments", evidence)
    assert "crypto_payment_fit" not in metrics
    assert "payment_activity" not in metrics



def test_automated_metrics_do_not_invent_missing_dimensions():
    metrics = build_automated_commercial_metrics(
        "market_making_hft",
        [_evidence("market_making_or_hft_activity", "Provides market-making services.")],
    )
    assert set(metrics) == {"liquidity_and_trading_activity"}



def test_exchange_symbol_attribution_and_market_context_never_create_company_metrics():
    evidence = [
        _evidence(
            "company_exchange_symbol_attribution",
            "Our Binance spot trading symbol is ABCUSDT; 24-hour exchange volume is $90 million.",
        ),
        _evidence(
            "exchange_market_context",
            "ABCUSDT has deep order-book liquidity and high trading volume.",
        ),
    ]

    assert build_automated_commercial_metrics("market_making_hft", evidence) == {}

def test_automated_metrics_reject_unknown_pipeline():
    with pytest.raises(ValueError, match="Unsupported"):
        build_automated_commercial_metrics("unknown", [])

def test_cex_dex_liquidity_activity_supports_activity_metric_not_market_quality_need():
    evidence = [
        _evidence(
            "cex_dex_liquidity_management",
            "Example Exchange provides CEX and DEX liquidity management.",
        ),
    ]
    metrics = build_automated_commercial_metrics("market_making_hft", evidence)
    assert set(metrics) == {"liquidity_and_trading_activity"}
    assert metrics["liquidity_and_trading_activity"]["value"] == 70.0

def test_existing_crypto_payment_product_disclosure_does_not_create_integration_fit_metric():
    evidence = [
        _evidence("crypto_payment_product_or_infrastructure", "Stablecoin payment API and merchant settlement rails."),
        _evidence("business_customer_or_merchant_focus", "Supports merchants across several countries."),
    ]
    metrics = build_automated_commercial_metrics("crypto_payments", evidence)
    assert "crypto_payment_fit" not in metrics
    assert "payment_activity" not in metrics
