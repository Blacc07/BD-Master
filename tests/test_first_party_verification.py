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
