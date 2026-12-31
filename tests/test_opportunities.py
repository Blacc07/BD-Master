import pytest

from bd_master.qualification.opportunities import build_business_opportunities


def test_hft_opportunities_are_evidence_linked_and_pipeline_specific():
    decision = {
        "pipeline": "market_making_hft",
        "evidence": [
            {
                "claim": "market_making_or_hft_activity",
                "source_url": "https://maker.example/markets",
                "excerpt": "Provides market-making and liquidity.",
            },
            {
                "claim": "institutional_or_professional_presence",
                "source_url": "https://registry.example/entity",
                "excerpt": "Registered institutional market participant.",
            },
            {
                "claim": "market_making_or_hft_activity",
                "source_url": "https://maker.example/about",
                "excerpt": "Duplicate claim should not duplicate opportunity.",
            },
            {
                "claim": "crypto_payment_product_or_infrastructure",
                "source_url": "https://maker.example/payments",
                "excerpt": "Not relevant to HFT opportunity rules.",
            },
        ],
    }

    opportunities = build_business_opportunities(decision)

    assert [item["opportunity"] for item in opportunities] == [
        "Market-making and liquidity partnership",
        "Institutional market-access partnership",
    ]
    assert all(item["evidence_source"].startswith("https://") for item in opportunities)
    assert opportunities[0]["evidence_excerpt"] == "Provides market-making and liquidity."


def test_crypto_payment_opportunities_are_evidence_linked():
    opportunities = build_business_opportunities({
        "pipeline": "crypto_payments",
        "evidence": [
            {
                "claim": "crypto_payment_product_or_infrastructure",
                "source_url": "https://pay.example/product",
                "excerpt": "Stablecoin payment API.",
            },
            {
                "claim": "business_customer_or_merchant_focus",
                "source_url": "https://pay.example/merchants",
                "excerpt": "Serving online merchants.",
            },
        ],
    })

    assert [item["opportunity"] for item in opportunities] == [
        "Crypto and stablecoin payment infrastructure",
        "Merchant settlement and payout partnership",
    ]


def test_opportunity_builder_rejects_unknown_pipeline_and_bad_evidence():
    with pytest.raises(ValueError, match="Unsupported"):
        build_business_opportunities({"pipeline": "unknown", "evidence": []})
    with pytest.raises(ValueError, match="must be a list"):
        build_business_opportunities({"pipeline": "crypto_payments", "evidence": {}})


def test_payment_platform_activity_creates_reviewable_service_opportunity():
    opportunities = build_business_opportunities({
        "pipeline": "crypto_payments",
        "evidence": [{
            "claim": "payment_platform_or_checkout_activity",
            "source_url": "https://commerce.example/payments",
            "excerpt": "The company operates merchant checkout for business customers.",
        }],
    })
    assert opportunities[0]["opportunity"] == "Crypto payment integration fit for an existing payment platform"
    assert opportunities[0]["evidence_source"] == "https://commerce.example/payments"
