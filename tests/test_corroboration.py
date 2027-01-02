import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.corroboration import assess_discovery_signal


def signal(**overrides):
    item = {
        "signal_id": "sig-1", "pipeline": "market_making_hft",
        "source_name": "Industry News RSS", "publisher": "Market Journal",
        "article_url": "https://news.example.net/story/market-making-firm",
        "title": "Institutional market-making activity expands",
        "summary": "The firm provides liquidity and market making for digital asset venues.",
        "published_at": "2026-12-20T10:00:00Z",
        "observed_at": "2026-12-23T10:00:00+00:00",
    }
    item.update(overrides)
    return item


def test_external_rss_domain_and_activity_phrase_create_support_candidate():
    result = assess_discovery_signal(signal(), official_website="https://company.example.com")
    assert result["status"] == "INDEPENDENT_SUPPORT_CANDIDATE"
    assert result["domain_relationship"] == "EXTERNAL_PUBLISHER_DOMAIN"
    assert result["matched_claims"][0]["claim_category"] == "DIRECT_MARKET_MAKING"
    assert result["qualification_usable"] is False
    # A publisher saying a firm provides market making is activity evidence,
    # not evidence that the firm is procuring market-making services.
    assert result["buying_intent"]["classification"] == "NO_DEMONSTRATED_NEED"
    assert result["buying_intent"]["qualification_effect"] == "NONE"


def test_same_company_domain_is_not_independent():
    item = signal(article_url="https://news.company.example.com/story")
    result = assess_discovery_signal(item, official_website="https://company.example.com")
    assert result["status"] == "NON_INDEPENDENT_SOURCE"


def test_external_article_without_explicit_activity_phrase_is_not_support():
    item = signal(title="Markets report", summary="A general digital asset industry update.")
    result = assess_discovery_signal(item, official_website="https://company.example.com")
    assert result["status"] == "NO_EXPLICIT_ACTIVITY_MATCH"


def test_payment_pipeline_matches_merchant_payment_activity():
    item = signal(
        pipeline="crypto_payments",
        title="Payment provider launches merchant stablecoin settlement",
        summary="The business offers stablecoin payments and merchant settlement.",
    )
    result = assess_discovery_signal(item, official_website="https://company.example.com")
    assert result["status"] == "INDEPENDENT_SUPPORT_CANDIDATE"
    assert result["matched_claims"][0]["claim_category"] == "CRYPTO_PAYMENT_PROCESSING"


def test_http_article_is_not_accepted_as_independent_source():
    with pytest.raises(ValueError, match="HTTPS"):
        assess_discovery_signal(signal(article_url="http://news.example.net/story"),
                                official_website="https://company.example.com")


def test_persist_corroboration_requires_company_linked_signal_and_is_idempotent(tmp_path):
    repo = SQLiteRepository(tmp_path / "corroboration.sqlite3")
    company = Company("Example Markets", "https://company.example.com")
    repo.save_company(company)
    with sqlite3.connect(tmp_path / "corroboration.sqlite3") as db:
        db.execute(
            """INSERT INTO discovery_signals(
               signal_id,pipeline,source_name,feed_url,article_url,title,summary,publisher,
               published_at,matched_terms_json,observed_at,review_state,company_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("sig-1","market_making_hft","Industry News RSS","https://news.example.net/feed",
             "https://news.example.net/story/market-making-firm",
             "Institutional market-making activity expands",
             "The firm provides liquidity and market making for venues.",
             "Market Journal","2026-12-20T10:00:00Z","[]",
             "2026-12-23T10:00:00+00:00","PROMOTED_TO_COMPANY",company.company_id),
        )
    linked = repo.list_company_discovery_signals(company.company_id)
    assessment = assess_discovery_signal(linked[0], official_website=company.website)
    first = repo.save_corroboration_candidate(company.company_id, assessment)
    second = repo.save_corroboration_candidate(company.company_id, assessment)
    assert first == second
    records = repo.list_corroboration_candidates(company.company_id)
    assert len(records) == 1
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] == 0
    assert [e["action"] for e in repo.list_audit_events(company.company_id)].count(
        "independent_corroboration_candidate_saved"
    ) == 1


def test_corroboration_candidate_is_never_inserted_into_qualification_evidence(tmp_path):
    repo = SQLiteRepository(tmp_path / "corroboration.sqlite3")
    company = Company("Example Markets", "https://company.example.com")
    repo.save_company(company)
    with sqlite3.connect(tmp_path / "corroboration.sqlite3") as db:
        db.execute(
            """INSERT INTO discovery_signals(
               signal_id,pipeline,source_name,feed_url,article_url,title,summary,
               matched_terms_json,observed_at,review_state,company_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            ("sig-1","market_making_hft","Industry RSS","https://news.example.net/feed",
             "https://news.example.net/story","Market making","Market making for clients.",
             "[]","2026-12-23T10:00:00+00:00","PROMOTED_TO_COMPANY",company.company_id),
        )
    item=repo.list_company_discovery_signals(company.company_id)[0]
    assessment=assess_discovery_signal(item,official_website=company.website)
    repo.save_corroboration_candidate(company.company_id,assessment)
    with sqlite3.connect(tmp_path / "corroboration.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0


def test_cannot_persist_unlinked_signal(tmp_path):
    repo = SQLiteRepository(tmp_path / "corroboration.sqlite3")
    company = Company("Example Markets", "https://company.example.com")
    repo.save_company(company)
    assessment = assess_discovery_signal(signal(), official_website=company.website)
    with pytest.raises(ValueError, match="not linked"):
        repo.save_corroboration_candidate(company.company_id, assessment)



def test_known_affiliated_publisher_is_not_independent_support():
    result = assess_discovery_signal(
        signal(),
        official_website="https://company.example.com",
        known_affiliated_domains=["example.net"],
    )
    assert result["status"] == "NON_INDEPENDENT_SOURCE"
    assert result["source_provenance"]["relationship_status"] == "KNOWN_AFFILIATED_DOMAIN"
    assert result["source_provenance"]["independent_publisher_verified"] is False


def test_same_publisher_domain_is_identified_across_signals():
    result = assess_discovery_signal(
        signal(),
        official_website="https://company.example.com",
        prior_source_urls=["news.example.net"],
    )
    assert result["status"] == "NON_INDEPENDENT_SOURCE"
    assert result["source_provenance"]["relationship_status"] == "SAME_PUBLISHER_DOMAIN"


def test_exact_duplicate_article_on_another_domain_is_not_independent():
    item = signal()
    body = item["title"] + " " + item["summary"]
    from bd_master.research.source_independence import content_fingerprint
    result = assess_discovery_signal(
        item,
        official_website="https://company.example.com",
        prior_content_fingerprints=[content_fingerprint(body)],
    )
    assert result["status"] == "NON_INDEPENDENT_SOURCE"
    assert result["source_provenance"]["relationship_status"] == "DUPLICATE_CONTENT_ACROSS_DOMAINS"
