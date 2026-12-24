from bd_master.research.crypto_payment_external_corroboration import assess_external_payment_claims
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company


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
    assert result["claims"][0]["corroboration_status"] == "AMOUNT_MATCH_PERIOD_UNRESOLVED"
    assert result["claims"][0]["first_party_claim_match_status"] == "EXACT_AMOUNT_AND_UNIT_MATCH_PERIOD_UNRESOLVED"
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



def test_external_corroboration_persists_idempotently_and_is_audited(tmp_path):
    repo = SQLiteRepository(tmp_path / "external-corroboration.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    candidate = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    first = repo.save_crypto_payment_external_corroboration(
        registered.company_id, candidate, actor="test",
    )
    second = repo.save_crypto_payment_external_corroboration(
        registered.company_id, candidate, actor="test",
    )
    records = repo.list_crypto_payment_external_corroboration(registered.company_id)
    assert first == second
    assert len(records) == 1
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] == 0
    assert records[0]["candidate"]["claims"][0]["qualification_usable"] is False
    assert [event["action"] for event in repo.list_audit_events(registered.company_id)].count(
        "crypto_payment_external_corroboration_saved"
    ) == 1


def test_external_corroboration_storage_rejects_qualification_promotion(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "external-corroboration-unsafe.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    candidate = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    candidate["qualification_usable"] = True
    with pytest.raises(ValueError, match="unreviewed, non-qualifying"):
        repo.save_crypto_payment_external_corroboration(registered.company_id, candidate)


def test_external_corroboration_is_not_inserted_into_qualification_evidence(tmp_path):
    import sqlite3

    repo = SQLiteRepository(tmp_path / "external-corroboration-isolated.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    candidate = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    repo.save_crypto_payment_external_corroboration(registered.company_id, candidate)
    with sqlite3.connect(tmp_path / "external-corroboration-isolated.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0



def test_external_corroboration_rejects_forged_first_party_claim_references(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "external-corroboration-forged-link.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    candidate = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    candidate["claims"][0]["corroboration_status"] = "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
    candidate["claims"][0]["matching_first_party_claim_ids"] = [999999]
    with pytest.raises(ValueError, match="missing or mismatched first-party claim"):
        repo.save_crypto_payment_external_corroboration(registered.company_id, candidate)



def test_identical_article_body_on_another_publisher_is_not_independent_corroboration():
    body = "Example Pay Services processed USD 2.5 million in merchant payments."
    first = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article(body, "https://news-one.example.org/story"),
    )
    second = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article(body, "https://news-two.example.net/story"),
        prior_external_candidates=[{"corroboration_id": 41, "candidate": first}],
    )
    assert second["content_fingerprint"] == first["content_fingerprint"]
    assert second["content_duplicate_status"] == "EXACT_CROSS_PUBLISHER_DUPLICATE"
    assert second["duplicate_corroboration_ids"] == [41]
    assert second["claims"][0]["first_party_claim_match_status"] == "NO_EXACT_AMOUNT_UNIT_AND_PERIOD_MATCH"
    assert second["claims"][0]["corroboration_status"] == "DUPLICATE_CONTENT_NOT_INDEPENDENT"
    assert second["qualification_usable"] is False


def test_identical_article_body_from_same_publisher_is_repeat_not_independent():
    body = "Example Pay Services processed USD 2.5 million in merchant payments."
    first = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article(body, "https://news.example.org/story-one"),
    )
    second = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article(body, "https://news.example.org/story-two"),
        prior_external_candidates=[{"corroboration_id": 42, "candidate": first}],
    )
    assert second["content_duplicate_status"] == "SAME_PUBLISHER_REPEAT_CONTENT"
    assert second["claims"][0]["corroboration_status"] == "DUPLICATE_CONTENT_NOT_INDEPENDENT"


def test_repository_detects_cross_publisher_duplicate_even_without_caller_hint(tmp_path):
    repo = SQLiteRepository(tmp_path / "external-corroboration-syndication.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    body = "Example Pay Services processed USD 2.5 million in merchant payments."
    first = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article(body, "https://news-one.example.org/story"),
    )
    first_id = repo.save_crypto_payment_external_corroboration(
        registered.company_id, first, actor="test",
    )
    # Deliberately omit prior_external_candidates: persistence is the final guard.
    second = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article(body, "https://news-two.example.net/story"),
    )
    repo.save_crypto_payment_external_corroboration(
        registered.company_id, second, actor="test",
    )
    records = repo.list_crypto_payment_external_corroboration(registered.company_id)
    duplicate = next(item for item in records if item["source_url"] == "https://news-two.example.net/story")
    assert duplicate["candidate"]["content_duplicate_status"] == "EXACT_CROSS_PUBLISHER_DUPLICATE"
    assert duplicate["candidate"]["duplicate_corroboration_ids"] == [first_id]
    assert duplicate["candidate"]["claims"][0]["corroboration_status"] == "DUPLICATE_CONTENT_NOT_INDEPENDENT"



def test_external_candidate_marks_different_domain_as_unverified_not_independent():
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
    )
    assert result["independence_assessment"] == "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED"
    assert result["source_provenance"]["independent_publisher_verified"] is False
    assert result["qualification_usable"] is False


def test_external_candidate_detects_known_affiliated_publisher_domain():
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
        known_affiliated_domains=["example.org"],
    )
    assert result["independence_assessment"] == "KNOWN_AFFILIATED_DOMAIN"
    assert result["source_provenance"]["qualification_usable"] is False


def test_external_candidate_identifies_prior_publisher_domain():
    result = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("Example Pay Services processed USD 2.5 million in merchant payments."),
        prior_external_candidates=[{
            "publisher_domain": "news.example.org",
            "candidate": {
                "publisher_domain": "news.example.org",
                "source_url": "https://news.example.org/older-story",
                "content_fingerprint": "different-content",
            },
        }],
    )
    assert result["independence_assessment"] == "SAME_PUBLISHER_DOMAIN"


def test_first_party_and_external_claim_match_requires_same_explicit_period():
    prior = [{
        "claim_id": 27,
        "claim": {
            "claim_type": "PAYMENT_VALUE_CLAIM",
            "normalized_numeric_value": "2500000",
            "unit": "USD",
            "reporting_period_text": "Q1 2026",
            "reporting_period_status": "EXPLICIT",
        },
    }]
    matching = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("In Q1 2026, Example Pay Services processed USD 2.5 million in merchant payments."),
        prior,
    )
    assert matching["claims"][0]["first_party_claim_match_status"] == "EXACT_AMOUNT_UNIT_AND_EXPLICIT_PERIOD_MATCH_CANDIDATE"
    assert matching["claims"][0]["corroboration_status"] == "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
    assert matching["claims"][0]["matching_first_party_claim_ids"] == [27]

    mismatched = assess_external_payment_claims(
        company(), "https://examplepayservices.com",
        article("In Q2 2026, Example Pay Services processed USD 2.5 million in merchant payments."),
        prior,
    )
    assert mismatched["claims"][0]["first_party_claim_match_status"] == "NO_EXACT_AMOUNT_UNIT_AND_PERIOD_MATCH"
    assert mismatched["claims"][0]["matching_first_party_claim_ids"] == []


def test_persistence_rejects_forged_period_mismatch_on_first_party_link(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "period-mismatch.sqlite3")
    registered = Company("Example Pay Services", "https://examplepayservices.com")
    repo.save_company(registered)
    from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
    first_party = extract_crypto_payment_metric_claims(
        {
            "purpose": "product",
            "source_url": "https://examplepayservices.com/payments",
            "page_title": "Payments",
            "extracted_text": "In Q1 2026, we processed USD 2.5 million in merchant payments.",
            "retrieved_at": "2026-12-23T10:00:00+00:00",
            "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        },
        official_website=registered.website,
    )
    first_id = repo.save_crypto_payment_metric_claims(registered.company_id, first_party, actor="test")[0]
    external = assess_external_payment_claims(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article("In Q2 2026, Example Pay Services processed USD 2.5 million in merchant payments."),
        [{"claim_id": first_id, "claim": first_party["claims"][0]}],
    )
    external["claims"][0]["matching_first_party_claim_ids"] = [first_id]
    with pytest.raises(ValueError, match="mismatched first-party claim"):
        repo.save_crypto_payment_external_corroboration(registered.company_id, external, actor="test")
