import json
from datetime import datetime, timezone

from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master import __main__ as cli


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


def test_metric_claims_persist_idempotently_and_are_audited(tmp_path):
    repo = SQLiteRepository(tmp_path / "metric-claims.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    result = extract_crypto_payment_metric_claims(
        observation("We processed USD 2.5 million in merchant payments for 1,200 merchants."),
        official_website=company.website,
    )
    first = repo.save_crypto_payment_metric_claims(company.company_id, result, actor="test")
    second = repo.save_crypto_payment_metric_claims(company.company_id, result, actor="test")
    records = repo.list_crypto_payment_metric_claims(company.company_id)
    assert first == second
    assert len(records) == 2
    assert all(item["review_status"] == "UNREVIEWED" for item in records)
    assert all(item["qualification_usable"] == 0 for item in records)
    assert [event["action"] for event in repo.list_audit_events(company.company_id)].count(
        "crypto_payment_metric_claim_saved"
    ) == 2


def test_metric_claims_cannot_be_promoted_on_persistence(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "metric-claims-unsafe.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    result = extract_crypto_payment_metric_claims(
        observation("We processed USD 2.5 million in merchant payments."),
        official_website=company.website,
    )
    result["qualification_usable"] = True
    with pytest.raises(ValueError, match="unreviewed, non-qualifying"):
        repo.save_crypto_payment_metric_claims(company.company_id, result)


def test_metric_claims_are_not_added_to_qualification_evidence(tmp_path):
    import sqlite3

    repo = SQLiteRepository(tmp_path / "metric-claims-isolated.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    result = extract_crypto_payment_metric_claims(
        observation("We processed USD 2.5 million in merchant payments."),
        official_website=company.website,
    )
    repo.save_crypto_payment_metric_claims(company.company_id, result)
    with sqlite3.connect(tmp_path / "metric-claims-isolated.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0


def test_fundraising_and_revenue_figures_are_not_mislabelled_as_payment_volume():
    result = extract_crypto_payment_metric_claims(
        observation("We raised USD 25 million to build our merchant payment platform."),
        official_website="https://example.com",
    )
    assert result["claim_count"] == 0


def test_payment_context_must_be_in_the_same_sentence_as_the_number():
    result = extract_crypto_payment_metric_claims(
        observation("We raised USD 25 million. Our platform supports merchant payments."),
        official_website="https://example.com",
    )
    assert result["claim_count"] == 0


def test_explicit_reporting_period_is_preserved_without_inference():
    explicit = extract_crypto_payment_metric_claims(
        observation("During Q1 2026, we processed USD 2.5 million in merchant payments."),
        official_website="https://example.com",
    )["claims"][0]
    unstated = extract_crypto_payment_metric_claims(
        observation("We processed USD 2.5 million in merchant payments."),
        official_website="https://example.com",
    )["claims"][0]
    assert explicit["reporting_period_text"] == "Q1 2026"
    assert explicit["reporting_period_status"] == "EXPLICIT"
    assert unstated["reporting_period_text"] is None
    assert unstated["reporting_period_status"] == "NOT_STATED"


def test_claim_excerpt_is_limited_to_its_sentence():
    result = extract_crypto_payment_metric_claims(
        observation("We raised USD 25 million. In 2026, we processed USD 2.5 million in merchant payments."),
        official_website="https://example.com",
    )
    claim = result["claims"][0]
    assert "raised" not in claim["excerpt"].lower()
    assert "processed USD 2.5 million" in claim["excerpt"]


def _reviewable_payment_claim(repo, tmp_path, *, period="Q4 2026"):
    company = Company("Reviewable Payments", "https://reviewable.example")
    repo.save_company(company)
    period_prefix = f"During {period}, " if period else ""
    result = extract_crypto_payment_metric_claims(
        observation(
            f"{period_prefix}we processed USD 2.5 million in merchant payments.",
            source="https://reviewable.example/payments",
        ),
        official_website=company.website,
    )
    claim_id = repo.save_crypto_payment_metric_claims(company.company_id, result, actor="test")[0]
    return company, claim_id


def test_payment_claim_review_cli_creates_audited_metric(tmp_path, capsys, monkeypatch):
    database = tmp_path / "payment-claim-review-cli.sqlite3"
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst-cli")
    repo = SQLiteRepository(database)
    company, claim_id = _reviewable_payment_claim(repo, tmp_path)
    cli.main([
        "metric", "review-payment-claim", company.company_id, str(claim_id),
        "--decision", "APPROVE_AS_METRIC",
        "--reviewer", "analyst-cli",
        "--name", "crypto_payment_fit",
        "--value", "78",
        "--evidence-claim", "crypto_payment_product_or_infrastructure",
        "--observed-at", "2026-12-23T10:00:00+00:00",
        "--method", "Reviewed against the payment activity rubric.",
        "--evidence-confidence", "0.85",
        "--notes", "Period and source checked.",
        "--db", str(database),
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == "APPROVE_AS_METRIC"
    assert result["metric_id"] is not None
    assert repo.list_reviewed_commercial_metrics(company.company_id, "crypto_payments")["crypto_payment_fit"]["value"] == 78


def test_line_break_is_a_claim_boundary_not_payment_context():
    result = extract_crypto_payment_metric_claims(
        observation("USD 25 million\nMerchant payments are supported by our platform."),
        official_website="https://example.com",
    )
    assert result["claim_count"] == 0
