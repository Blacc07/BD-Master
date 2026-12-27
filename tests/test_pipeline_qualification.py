from datetime import datetime, timezone

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.signals import DiscoverySignal
from bd_master.models import Evidence, Pipeline


def make_signal(article_url):
    return DiscoverySignal(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        source_name="News feed",
        feed_url="https://publisher.example/rss",
        article_url=article_url,
        title="Stablecoin merchant payments",
        summary="News about payment infrastructure.",
        publisher="Publisher",
        published_at="2026-12-22T10:00:00Z",
        matched_terms=("stablecoin", "merchant"),
        observed_at=datetime.now(timezone.utc),
    )


def create_reviewed_company(repo):
    signal = make_signal("https://publisher.example/story-qualify")
    repo.save_signals([signal])
    repo.update_signal_review(signal.signal_id, "IN_REVIEW", actor="analyst")
    company_id = repo.promote_signal(
        signal.signal_id,
        "Example Payments",
        "https://example.com",
        "https://example.com/about",
        "Example Payments operates this company and product.",
        actor="analyst",
    )
    return company_id


def evidence(url, claim, excerpt):
    return Evidence(
        source_name="Official company website",
        source_url=url,
        claim=claim,
        excerpt=excerpt,
        confidence=0.8,
    )


def test_pipeline_qualification_requires_all_required_claims(tmp_path):
    repo = SQLiteRepository(tmp_path / "qualification.sqlite3")
    company_id = create_reviewed_company(repo)

    repo.add_evidence(
        company_id, Pipeline.CRYPTO_PAYMENTS.value,
        evidence("https://example.com/product", "crypto_payment_integration_intent",
                 "The company plans to integrate stablecoin payments."),
        actor="analyst",
    )
    partial = repo.qualify_opportunity(company_id, Pipeline.CRYPTO_PAYMENTS.value, actor="analyst")
    assert partial["status"] == "REVIEW_REQUIRED"
    assert any("business_customer_or_merchant_focus" in reason for reason in partial["reasons"])

    repo.add_evidence(
        company_id, Pipeline.CRYPTO_PAYMENTS.value,
        evidence("https://example.com/business", "business_customer_or_merchant_focus",
                 "The platform serves merchants and business payment providers."),
        actor="analyst",
    )
    repo.add_evidence(
        company_id, Pipeline.CRYPTO_PAYMENTS.value,
        evidence("https://example.com/operations", "operational_business",
                 "The company is currently serving merchants."),
        actor="analyst",
    )
    qualified = repo.qualify_opportunity(company_id, Pipeline.CRYPTO_PAYMENTS.value, actor="analyst")
    assert qualified["status"] == "QUALIFIED"
    assert qualified["evidence_count"] == 4
    assert qualified["score"] > 0


def test_evidence_is_scoped_to_pipeline_and_exclusions_reject(tmp_path):
    repo = SQLiteRepository(tmp_path / "pipeline-scope.sqlite3")
    company_id = create_reviewed_company(repo)
    repo.add_evidence(
        company_id, Pipeline.CRYPTO_PAYMENTS.value,
        evidence("https://example.com/product", "crypto_payment_product_or_infrastructure",
                 "Stablecoin settlement for merchants."),
        actor="analyst",
    )
    crypto = repo.qualify_opportunity(company_id, Pipeline.CRYPTO_PAYMENTS.value, actor="analyst")
    hft = repo.qualify_opportunity(company_id, Pipeline.MARKET_MAKING_HFT.value, actor="analyst")
    assert crypto["status"] == "REVIEW_REQUIRED"
    assert hft["status"] == "REVIEW_REQUIRED"
    assert any("market_making_or_hft_activity" in reason for reason in hft["reasons"])

    repo.add_evidence(
        company_id, Pipeline.CRYPTO_PAYMENTS.value,
        evidence("https://example.com/consumer", "consumer_only_signal",
                 "This product is consumer-only."),
        actor="analyst",
    )
    rejected = repo.qualify_opportunity(company_id, Pipeline.CRYPTO_PAYMENTS.value, actor="analyst")
    assert rejected["status"] == "REJECTED"
    assert any("Hard exclusion" in reason for reason in rejected["reasons"])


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
