import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation


def make_assessment(text="Our payment gateway enables merchants to accept crypto payments.", source_url="https://www.example.com/payments"):
    observation = {
        "purpose": "product", "source_url": source_url, "page_title": "Payments",
        "extracted_text": text, "retrieved_at": "2026-12-23T10:00:00+00:00",
        "status": "UNREVIEWED", "qualification_effect": "NONE",
    }
    return assess_crypto_payment_first_party_observation(
        observation, official_website="https://example.com",
    )


def test_payment_platform_activity_is_reported_without_qualification_effect():
    result = make_assessment("Our payment gateway enables card payments and merchant checkout for merchants.")
    assert result["payment_platform_activity_found"] is True
    assert result["crypto_payment_support_found"] is False
    assert result["potential_crypto_payment_integration_fit"] is True
    assert result["qualification_usable"] is False
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_effect"] == "NONE"
    assert "buyer_fit_status" not in result


def test_existing_crypto_payment_support_is_not_mislabeled_as_a_gap():
    result = make_assessment("Our crypto payment gateway processes stablecoin payments for merchants.")
    assert result["payment_platform_activity_found"] is True
    assert result["crypto_payment_support_found"] is True
    assert result["potential_crypto_payment_integration_fit"] is False
    assert result["assessment"] == "CRYPTO_PAYMENT_SUPPORT_OBSERVED"


def test_consumer_wallet_language_alone_is_not_payment_platform_fit():
    result = make_assessment("Our personal crypto wallet helps consumers trade cryptocurrencies.")
    assert result["payment_platform_activity_found"] is False
    assert result["potential_crypto_payment_integration_fit"] is False


def test_negated_payment_claim_is_not_returned():
    result = make_assessment("We do not offer payment processing.")
    assert result["finding_count"] == 0


def test_non_official_lookalike_domain_is_rejected():
    with pytest.raises(ValueError, match="recorded official website"):
        make_assessment(source_url="https://example.com.attacker.test/payments")


def test_payment_assessment_persists_idempotently_and_is_audited(tmp_path):
    repo = SQLiteRepository(tmp_path / "payments.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    assessment = make_assessment()
    first = repo.save_crypto_payment_assessment(company.company_id, assessment)
    second = repo.save_crypto_payment_assessment(company.company_id, assessment)
    records = repo.list_crypto_payment_assessments(company.company_id)
    assert first == second
    assert len(records) == 1
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] == 0
    assert records[0]["assessment"]["assessment"] == "PAYMENT_PLATFORM_CRYPTO_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW"
    assert [event["action"] for event in repo.list_audit_events(company.company_id)].count(
        "crypto_payment_assessment_saved"
    ) == 1


def test_payment_assessment_cannot_be_used_for_qualification(tmp_path):
    repo = SQLiteRepository(tmp_path / "payments.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    assessment = make_assessment()
    assessment["qualification_usable"] = True
    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_crypto_payment_assessment(company.company_id, assessment)


def test_payment_assessment_is_not_added_to_qualification_evidence(tmp_path):
    repo = SQLiteRepository(tmp_path / "payments.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    repo.save_crypto_payment_assessment(company.company_id, make_assessment())
    with sqlite3.connect(tmp_path / "payments.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0

def test_seeking_external_payment_provider_is_not_existing_platform_activity():
    result = make_assessment("We are seeking an external crypto payment gateway and stablecoin processor.")
    assert result["payment_platform_activity_found"] is False
    assert result["crypto_payment_support_found"] is False
    assert result["potential_crypto_payment_integration_fit"] is False
