import pytest
from datetime import datetime, timezone

from bd_master.qualification.decision import evaluate_candidate


@pytest.mark.parametrize(
    ("pipeline", "excluded_claim", "checks", "evidence", "metrics"),
    [
        (
            "market_making_hft", "retail_only_signal",
            {
                "token_or_entity_identity_verified": "PASS",
                "active_market_activity": "PASS",
                "professional_market_presence": "PASS",
                "commercial_capacity": "PASS",
            },
            [
                ("company_identity_and_first_party_presence", "https://example.com/about"),
                ("market_making_or_hft_activity", "https://example.com/markets"),
                ("market_quality_need", "https://example.com/markets"),
                ("institutional_or_professional_presence", "https://example.com/institutional"),
                ("commercial_capacity", "https://example.com/capacity"),
                ("company_exchange_account_control", "https://registry.example/account"),
                ("verified_company_trading_activity", "https://regulator.example/trading"),
                ("retail_only_signal", "https://example.com/retail"),
            ],
            {
                "liquidity_and_trading_activity": ("https://example.com/markets", 80),
                "market_quality_need": ("https://example.com/markets", 80),
                "professional_maturity": ("https://example.com/institutional", 80),
            },
        ),
        (
            "crypto_payments", "consumer_only_signal",
            {
                "operational_business": "PASS",
                "genuine_payment_use_case": "PASS",
                "business_customer_or_merchant_focus": "PASS",
                "commercial_capacity": "PASS",
            },
            [
                ("company_identity_and_first_party_presence", "https://example.com/about"),
                ("operational_business", "https://example.com/operations"),
                ("crypto_payment_product_or_infrastructure", "https://example.com/payments"),
                ("payment_platform_or_checkout_activity", "https://example.com/payments"),
                ("business_customer_or_merchant_focus", "https://example.com/merchants"),
                ("commercial_capacity", "https://example.com/capacity"),
                ("verified_payment_activity", "https://processor.example/activity"),
                ("consumer_only_signal", "https://example.com/consumer"),
            ],
            {
                "operational_maturity": ("https://example.com/operations", 80),
                "payment_activity": ("https://processor.example/activity", 80),
                "expansion_and_adoption": ("https://example.com/merchants", 80),
            },
        ),
        (
            "crypto_payments", "crypto_payment_product_or_infrastructure",
            {
                "operational_business": "PASS",
                "genuine_payment_use_case": "PASS",
                "business_customer_or_merchant_focus": "PASS",
                "commercial_capacity": "PASS",
            },
            [
                ("company_identity_and_first_party_presence", "https://example.com/about"),
                ("operational_business", "https://example.com/operations"),
                ("payment_platform_or_checkout_activity", "https://example.com/payments"),
                ("crypto_payment_product_or_infrastructure", "https://example.com/crypto-payments"),
                ("business_customer_or_merchant_focus", "https://example.com/merchants"),
                ("commercial_capacity", "https://example.com/capacity"),
            ],
            {
                "operational_maturity": ("https://example.com/operations", 80),
                "crypto_payment_fit": ("https://example.com/payments", 80),
                "expansion_and_adoption": ("https://example.com/merchants", 80),
            },
        )
    ],
)
def test_explicit_exclusion_claim_overrides_positive_evidence(
    pipeline, excluded_claim, checks, evidence, metrics,
):
    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "pipeline": pipeline,
        "identity_status": "VERIFIED",
        "company_website": "https://example.com",
        "hard_checks": checks,
        "evidence": [
            {
                "source_name": "Reviewed acceptance source",
                "source_url": url,
                "observed_at": now,
                "excerpt": f"Reviewed claim: {claim}",
                "source_reliability": 0.99,
                "claim": claim,
            }
            for claim, url in evidence
        ],
        "commercial_metrics": {
            name: {
                "value": value,
                "source_url": url,
                "observed_at": now,
                "method": "Reviewed acceptance-test rubric",
            }
            for name, (url, value) in metrics.items()
        },
    }
    decision = evaluate_candidate(payload)
    assert excluded_claim in " ".join(decision.reasons)
    assert decision.status == "REJECTED"
    assert decision.submission_eligible is False

    unsupported_payload = {
        **payload,
        "evidence": [
            *payload["evidence"],
            {
                "source_name": "Independent reviewer",
                "source_url": "https://review.example/eligibility",
                "observed_at": now,
                "excerpt": "Reviewed evidence establishes unsupported entity status.",
                "source_reliability": 0.99,
                "claim": "unsupported_entity",
            },
        ],
    }
    unsupported_decision = evaluate_candidate(unsupported_payload)
    assert unsupported_decision.status == "REJECTED"
    assert unsupported_decision.submission_eligible is False
    assert "unsupported_entity" in " ".join(unsupported_decision.reasons)
