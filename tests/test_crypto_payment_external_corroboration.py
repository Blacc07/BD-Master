from bd_master.research.crypto_payment_external_corroboration import assess_external_payment_claims


def article(text, source="https://news.example.org/story"):
    return {
        "source_url": source,
        "page_title": "Example Pay Services payment growth",
        "extracted_text": text,
        "retrieved_at": "2026-12-23T10:00:00+00:00",
    }


def company():
    return {
        "company_id": "co-1",
        "name": "Example Pay Services",
    }


def test_external_article_requires_exact_company_identity_and_different_domain():
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    assert result["identity_match"] == "EXACT_COMPANY_NAME"
    assert result["publisher_domain_differs_from_company"] is True
    assert result["claim_count"] == 1
    assert result["claims"][0]["qualification_usable"] is False


def test_exact_first_party_amount_and_unit_is_only_a_corroboration_candidate():
    prior = [{
        "claim_id": 19,
        "claim": {
            "claim_type": "PAYMENT_VALUE_CLAIM",
            "normalized_numeric_value": "2500000",
            "unit": "USD",
        },
    }]
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
        prior,
    )
    assert result["claims"][0]["corroboration_status"] == "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
    assert result["claims"][0]["matching_first_party_claim_ids"] == [19]


def test_publisher_domain_must_differ_from_company_domain():
    import pytest
    with pytest.raises(ValueError, match="different publisher domain"):
        assess_external_payment_claims(
            company(), "https://examplepayservices.com",
            article("Example Pay Services processed USD 2.5 million in merchant payments.",
                    "https://news.examplepayservices.com/story"),
        )


def test_article_without_exact_identity_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="does not explicitly identify"):
        assess_external_payment_claims(
            company(), "https://examplepayservices.com",
            article("A payments provider processed USD 2.5 million in merchant payments."),
        )


def test_external_claim_does_not_match_different_units_or_amounts():
    prior = [{
        "claim_id": 19,
        "claim": {
            "claim_type": "PAYMENT_VALUE_CLAIM",
            "normalized_numeric_value": "2500000",
            "unit": "EUR",
        },
    }]
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
        prior,
    )
    assert result["claims"][0]["corroboration_status"] == "EXTERNAL_CLAIM_NO_EXACT_FIRST_PARTY_MATCH"


def test_external_article_claims_never_become_qualification_usable():
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False
