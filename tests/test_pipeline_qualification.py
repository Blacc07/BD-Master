"""Legacy database migration and qualification-policy invariants.

The actor-label repository qualification API is deliberately retired. Current
production qualification uses reviewed-evidence payloads and the signed
automated decision engine; hard-gate policy itself is covered in
test_qualification.py and decision scoring tests.
"""
import pytest

from bd_master.database.repository import SQLiteRepository, LegacyReviewerMutationDisabled
from bd_master.models import Company, Evidence, Opportunity, Pipeline
from bd_master.qualification.rules import qualify
from bd_master.scoring.score import score_opportunity


def test_repository_manual_qualification_actor_label_api_fails_closed(tmp_path):
    repo = SQLiteRepository(tmp_path / "qualification.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company)
    with pytest.raises(LegacyReviewerMutationDisabled, match="authenticated reviewer mutation service"):
        repo.qualify_opportunity(company.company_id, Pipeline.CRYPTO_PAYMENTS.value, actor="analyst")


def test_payment_platform_activity_is_required_instead_of_announced_crypto_integration_intent():
    partial = Opportunity(
        Pipeline.CRYPTO_PAYMENTS,
        evidence=[
            Evidence("Company website", "https://example.com/product",
                    "crypto_payment_integration_intent", "Plans to integrate stablecoin payments.")
        ],
    )
    qualify(partial)
    score_opportunity(partial)
    assert partial.status.value == "REVIEW_REQUIRED"
    assert any("payment_platform_or_checkout_activity" in reason for reason in partial.reasons)

    complete = Opportunity(
        Pipeline.CRYPTO_PAYMENTS,
        evidence=[
            Evidence("Company website", "https://example.com/product",
                    "payment_platform_or_checkout_activity", "Operates merchant checkout and card payment processing."),
            Evidence("Company website", "https://example.com/business",
                    "business_customer_or_merchant_focus", "Serves merchants."),
            Evidence("Company website", "https://example.com/operations",
                    "operational_business", "Currently operating merchant services."),
        ],
    )
    qualify(complete)
    assert complete.status.value == "QUALIFIED"


def test_old_evidence_schema_migrates_to_pipeline_scope(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE companies (
                company_id TEXT PRIMARY KEY, name TEXT NOT NULL, website TEXT NOT NULL,
                country TEXT, created_at TEXT NOT NULL
            );
            CREATE TABLE evidence (
                evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id TEXT NOT NULL REFERENCES companies(company_id),
                source_name TEXT NOT NULL, source_url TEXT NOT NULL, claim TEXT NOT NULL,
                excerpt TEXT NOT NULL, observed_at TEXT NOT NULL,
                confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
                UNIQUE(company_id, source_url, claim, excerpt)
            );
            INSERT INTO companies VALUES('c1','Legacy Co','https://legacy.example',NULL,'2026-12-22');
            INSERT INTO evidence(company_id,source_name,source_url,claim,excerpt,observed_at,confidence)
            VALUES('c1','Legacy','https://legacy.example/about','legacy_claim','Excerpt','2026-12-22',0.5);
        """)
    SQLiteRepository(path)
    with sqlite3.connect(path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(evidence)")}
        row = connection.execute("SELECT pipeline,claim FROM evidence").fetchone()
    assert "pipeline" in columns
    assert row == (None, "legacy_claim")


def test_hard_exclusion_policy_mappings_are_immutable():
    from bd_master.qualification.rules import (
        DEFAULT_RULES, PIPELINE_EXCLUDED_EVIDENCE_CLAIMS,
    )
    from bd_master.qualification.decision import PIPELINE_DIMENSIONS

    with pytest.raises(TypeError):
        PIPELINE_EXCLUDED_EVIDENCE_CLAIMS[Pipeline.CRYPTO_PAYMENTS.value] = frozenset()
    with pytest.raises(TypeError):
        DEFAULT_RULES[Pipeline.CRYPTO_PAYMENTS] = DEFAULT_RULES[Pipeline.MARKET_MAKING_HFT]
    with pytest.raises(TypeError):
        PIPELINE_DIMENSIONS["crypto_payments"] = PIPELINE_DIMENSIONS["market_making_hft"]
    with pytest.raises(TypeError):
        PIPELINE_DIMENSIONS["crypto_payments"]["payment_activity"] = 1.0
