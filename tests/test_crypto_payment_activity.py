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


def test_business_payment_language_is_candidate_not_qualification():
    result = make_assessment()
    assert result["assessment"] == "BUSINESS_PAYMENT_LANGUAGE_CANDIDATE"
    assert result["business_payment_language_found"] is True
    assert result["qualification_usable"] is False
    assert result["review_status"] == "UNREVIEWED"


def test_consumer_wallet_language_alone_is_not_business_payment_fit():
    result = make_assessment("Our personal crypto wallet helps consumers trade cryptocurrencies.")
    assert result["assessment"] == "CONSUMER_OR_EXCHANGE_LANGUAGE_ONLY"
    assert result["business_payment_language_found"] is False


def test_negated_payment_claim_is_not_returned():
    result = make_assessment("We do not offer crypto payment processing.")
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
    assert records[0]["assessment"]["assessment"] == "BUSINESS_PAYMENT_LANGUAGE_CANDIDATE"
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


@pytest.mark.parametrize(
    "text,expected_phrase",
    [
        ("We are evaluating stablecoin payment providers for our marketplace.", "evaluating stablecoin payment providers"),
        ("We are seeking a crypto payment integration provider for our marketplace.", "seeking a crypto payment integration provider"),
        ("The company is seeking a crypto payment gateway.", "seeking a crypto payment gateway"),
        ("We issued an RFP for a cryptocurrency payment processor.", "RFP for a cryptocurrency payment processor"),
        ("Vendor selection for a stablecoin payment integration is underway.", "Vendor selection for a stablecoin payment integration"),
        ("We plan to launch a stablecoin payment gateway for merchants.", "plan to launch a stablecoin payment gateway"),
    ],
)
def test_explicit_payment_vendor_procurement_is_flagged_as_unreviewed_buyer_fit(text, expected_phrase):
    result = make_assessment(text)
    assert result["buyer_fit_status"] == "POTENTIAL_BUYER_REQUIRES_REVIEW"
    assert result["buyer_fit_signal_count"] >= 1
    assert any(expected_phrase.lower() in item["signal_phrase"].lower()
               for item in result["buyer_fit_signals"])
    assert result["qualification_usable"] is False
    assert all(item["qualification_usable"] is False for item in result["buyer_fit_signals"])


def test_existing_payment_gateway_activity_is_not_misclassified_as_procurement_intent():
    result = make_assessment(
        "Our crypto payment gateway processes stablecoin payments for thousands of merchants."
    )
    assert result["business_payment_language_found"] is True
    assert result["buyer_fit_status"] == "NO_BUYER_SIGNAL_FOUND"
    assert result["buyer_fit_signal_count"] == 0


def test_negated_payment_vendor_search_is_not_flagged_as_buyer_intent():
    result = make_assessment(
        "We are not seeking a crypto payment gateway and have no plans to add stablecoin payments."
    )
    assert result["buyer_fit_status"] == "NO_BUYER_SIGNAL_FOUND"
    assert result["buyer_fit_signal_count"] == 0

def test_marketplace_context_alone_is_not_a_potential_payment_buyer():
    result = make_assessment(
        "We operate a large marketplace and support cross-border payments."
    )
    assert result["buyer_fit_signal_count"] >= 1
    assert result["explicit_payment_integration_intent"] is False
    assert result["buyer_fit_status"] == "BUYER_CONTEXT_ONLY"
