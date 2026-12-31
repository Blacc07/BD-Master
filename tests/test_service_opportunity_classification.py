from datetime import datetime, timezone

from bd_master.qualification.first_party_verification import verify_first_party_page
from bd_master.qualification.opportunities import build_business_opportunities


def test_first_party_verification_recognizes_cex_dex_liquidity_management():
    company = {
        "company_id": "company-1",
        "name": "Example Exchange",
        "website": "https://example.com",
    }
    page = {
        "source_url": "https://example.com/liquidity",
        "page_title": "Liquidity Services",
        "text": (
            "Example Exchange provides CEX and DEX liquidity management "
            "for centralized and decentralized trading venues."
        ),
        "retrieved_at": "2026-12-30T10:00:00+00:00",
        "structured_data": [],
    }
    result = verify_first_party_page(
        company, page, "market_making_hft",
        as_of=datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc),
    )
    claims = {item["claim"] for item in result["verified_claims"]}
    assert "market_making_or_hft_activity" in claims
    assert "cex_dex_liquidity_management" in claims


def test_market_making_hft_opportunities_are_distinct_and_show_procurement_intent():
    evidence = [
        {"claim": "market_making_or_hft_activity", "source_url": "https://example.com/markets", "excerpt": "Market activity."},
        {"claim": "market_making_activity", "source_url": "https://example.com/market-making", "excerpt": "Market making."},
        {"claim": "hft_activity", "source_url": "https://example.com/hft", "excerpt": "High-frequency trading."},
        {"claim": "cex_dex_liquidity_management", "source_url": "https://example.com/liquidity", "excerpt": "CEX and DEX liquidity management."},
        {"claim": "external_buying_mandate", "source_url": "https://example.com/procurement", "excerpt": "Seeking an external provider."},
    ]
    opportunities = build_business_opportunities({
        "pipeline": "market_making_hft", "evidence": evidence,
    })
    titles = {item["opportunity"] for item in opportunities}
    assert {
        "Market-making and liquidity partnership",
        "Market-making service opportunity",
        "High-frequency trading and execution opportunity",
        "CEX/DEX liquidity management opportunity",
        "External liquidity or execution provider procurement",
    } <= titles
    assert all(item["evidence_source"] for item in opportunities)


def test_crypto_payment_opportunity_surfaces_external_provider_procurement():
    opportunities = build_business_opportunities({
        "pipeline": "crypto_payments",
        "evidence": [
            {"claim": "crypto_payment_integration_intent", "source_url": "https://pay.example/roadmap", "excerpt": "Plans to integrate stablecoin payments."},
            {"claim": "external_buying_mandate", "source_url": "https://pay.example/procurement", "excerpt": "Seeking an external stablecoin payment processor."},
        ],
    })
    assert {item["opportunity"] for item in opportunities} == {
        "Crypto payment integration buyer opportunity",
        "External crypto-payment provider procurement",
    }
