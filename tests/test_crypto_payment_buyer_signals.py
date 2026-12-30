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


def test_buyer_side_platform_profile_is_separate_from_crypto_payment_provider_activity():
    result = _observe("We operate an e-commerce platform and marketplace for international merchants.")
    assert result["buyer_fit_status"] == "BUYER_CONTEXT_ONLY"
    assert result["explicit_payment_integration_intent"] is False
    assert result["buyer_fit_signal_count"] >= 2
    assert result["business_payment_language_found"] is False
    assert result["qualification_usable"] is False


def test_explicit_crypto_payment_integration_intent_is_detected_as_unreviewed_buyer_signal():
    result = _observe("We are planning to integrate stablecoin payments into our merchant checkout.")
    assert result["buyer_fit_status"] == "POTENTIAL_BUYER_REQUIRES_REVIEW"
    assert any(item["signal_category"] == "PAYMENT_INTEGRATION_INTENT" for item in result["buyer_fit_signals"])
    assert all(item["qualification_usable"] is False for item in result["buyer_fit_signals"])


def test_existing_crypto_payment_provider_activity_is_not_mislabeled_as_buyer_intent():
    result = _observe("Our payment gateway processes cryptocurrency payments for merchants.")
    assert result["business_payment_language_found"] is True
    assert result["buyer_fit_status"] == "NO_BUYER_SIGNAL_FOUND"


def test_current_crypto_payment_acceptance_is_not_future_integration_intent():
    result = _observe("We accept cryptocurrency at checkout today and already process stablecoin payments.")
    assert result["business_payment_language_found"] is True
    assert result["buyer_fit_status"] == "NO_BUYER_SIGNAL_FOUND"


def test_existing_payment_integration_product_copy_is_not_buyer_intent():
    result = _observe("Our API provides crypto payment integration for merchants today.")
    assert result["business_payment_language_found"] is True
    assert result["buyer_fit_status"] == "NO_BUYER_SIGNAL_FOUND"
