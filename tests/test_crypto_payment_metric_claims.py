from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims


def observation(text, *, source="https://www.example.com/payments"):
    return {
        "purpose": "product",
        "source_url": source,
        "page_title": "Merchant payments",
        "extracted_text": text,
        "retrieved_at": "2026-12-23T10:00:00+00:00",
        "status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }


def test_extracts_explicit_payment_value_and_merchant_count():
    result = extract_crypto_payment_metric_claims(
        observation("We processed USD 2.5 million in merchant payments for 1,200 merchants."),
        official_website="https://example.com",
    )
    assert result["claim_count"] == 2
    value, count = result["claims"]
    assert value["claim_type"] == "PAYMENT_VALUE_CLAIM"
    assert value["normalized_numeric_value"] == "2500000"
    assert value["unit"] == "USD"
    assert count["claim_type"] == "PAYMENT_ACTIVITY_COUNT_CLAIM"
    assert count["normalized_numeric_value"] == "1200"
    assert count["unit"] == "merchants"
    assert all(item["qualification_usable"] is False for item in result["claims"])


def test_money_scale_and_currency_are_normalized_without_fx_conversion():
    result = extract_crypto_payment_metric_claims(
        observation("Our platform processed €3.2m in payment volume."),
        official_website="https://example.com",
    )
    assert result["claims"][0]["normalized_numeric_value"] == "3200000"
    assert result["claims"][0]["unit"] == "EUR"


def test_unrelated_financial_numbers_are_not_extracted():
    result = extract_crypto_payment_metric_claims(
        observation("We raised $25 million and have 40 employees. No payment volume is stated."),
        official_website="https://example.com",
    )
    assert result["claim_count"] == 0


def test_lookalike_domain_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="recorded official website"):
        extract_crypto_payment_metric_claims(
            observation("We processed $5 million in payments.",
                        source="https://example.com.attacker.test/claims"),
            official_website="https://example.com",
        )


def test_stale_or_reviewed_page_status_does_not_pass():
    import pytest
    item = observation("We processed $5 million in payments.")
    item["status"] = "REVIEWED"
    with pytest.raises(ValueError, match="unreviewed"):
        extract_crypto_payment_metric_claims(item, official_website="https://example.com")


def test_requires_timezone_aware_retrieval_timestamp():
    import pytest
    item = observation("We processed $5 million in payments.")
    item["retrieved_at"] = "2026-12-23T10:00:00"
    with pytest.raises(ValueError, match="timezone"):
        extract_crypto_payment_metric_claims(item, official_website="https://example.com")


def test_only_explicit_page_types_are_accepted():
    import pytest
    item = observation("We processed $5 million in payments.")
    item["purpose"] = "leadership"
    with pytest.raises(ValueError, match="company, product"):
        extract_crypto_payment_metric_claims(item, official_website="https://example.com")
