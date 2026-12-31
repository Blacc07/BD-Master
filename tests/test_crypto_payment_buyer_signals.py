from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation


def _observe(text):
    return assess_crypto_payment_first_party_observation(
        {
            "purpose": "company",
            "source_url": "https://platform.example/about",
            "page_title": "About Platform",
            "extracted_text": text,
            "retrieved_at": "2026-12-27T10:00:00+00:00",
            "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        },
        official_website="https://platform.example",
    )


def test_payment_platform_is_identified_from_observable_business_activity():
    result = _observe("We operate a merchant checkout and payment gateway for international businesses.")
    assert result["payment_platform_activity_found"] is True
    assert result["merchant_or_b2b_activity_found"] is True
    assert result["potential_crypto_payment_integration_fit"] is True
    assert result["qualification_usable"] is False


def test_announced_crypto_payment_roadmap_is_not_required_for_platform_fit():
    result = _observe("Our online checkout supports card payments and bank transfer payments for merchants.")
    assert result["payment_platform_activity_found"] is True
    assert result["potential_crypto_payment_integration_fit"] is True


def test_existing_crypto_payment_support_is_distinguished_from_platform_fit():
    result = _observe("Our payment gateway processes cryptocurrency payments for merchants.")
    assert result["payment_platform_activity_found"] is True
    assert result["crypto_payment_support_found"] is True
    assert result["potential_crypto_payment_integration_fit"] is False


def test_no_payment_activity_is_not_inferred_from_unrelated_company_copy():
    result = _observe("We build software for businesses.")
    assert result["payment_platform_activity_found"] is False
    assert result["potential_crypto_payment_integration_fit"] is False
    assert "buyer_fit_status" not in result
