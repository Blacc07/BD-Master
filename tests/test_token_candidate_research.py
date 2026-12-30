from datetime import datetime, timezone
import json
import sqlite3

import pytest

from bd_master.token_candidate_store import persist_token_candidates, set_token_candidate_review_status
from bd_master.token_candidate_research import (
    extract_service_interest_signals,
    analyze_commercial_intent,
    list_token_candidate_project_observations,
    research_token_candidate,
)


def _candidate():
    return {
        "chain_id": "ethereum", "token_address": "0xabc",
        "token_name": "Example Protocol", "token_symbol": "EXP",
        "project_url": "https://example.org",
        "signals": ["dexscreener_pair_search"],
        "source_urls": ["https://api.dexscreener.com/latest/dex/search?q=example"],
        "market_observations": {}, "qualification_usable": False,
    }


def _db_with_candidate(tmp_path):
    db = tmp_path / "bd.sqlite3"
    persist_token_candidates(db, [_candidate()], observed_at=datetime.now(timezone.utc).isoformat())
    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT PRIMARY KEY,name TEXT,website TEXT,country TEXT,created_at TEXT)")
    connection.execute("""
        CREATE TABLE audit_events(
            event_id INTEGER PRIMARY KEY,entity_id TEXT,action TEXT,actor TEXT,
            details_json TEXT,occurred_at TEXT
        )
    """)
    connection.commit()
    connection.close()
    return db


def test_service_phrase_extraction_is_literal_bounded_and_pipeline_scoped():
    result = extract_service_interest_signals(
        "We provide CEX liquidity and token launch support. Merchants can accept crypto payments."
    )
    assert "cex_dex_liquidity" in result
    assert "crypto_payments" in result
    assert result["cex_dex_liquidity"][0]["phrase"] == "cex liquidity"
    assert result["crypto_payments"][0]["phrase"] == "accept crypto"
    assert "market_making_hft" not in result


def test_service_phrase_extraction_rejects_unbounded_limits():
    with pytest.raises(ValueError):
        extract_service_interest_signals("market making", max_per_pipeline=1000)


def test_first_party_token_research_persists_only_unqualified_observation(tmp_path, monkeypatch):
    db = _db_with_candidate(tmp_path)
    observed_at = datetime.now(timezone.utc).isoformat()
    page = {
        "source_url": "https://example.org/",
        "page_title": "Example Protocol",
        "retrieved_at": observed_at,
        "text": "Example Protocol provides market making and CEX liquidity. Merchants can accept crypto payments.",
        "structured_data": [json.dumps({
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": "Example Protocol",
            "url": "https://example.org",
            "legalName": "Example Protocol Ltd",
        })],
    }
    monkeypatch.setattr(
        "bd_master.token_candidate_research.inspect_first_party_page",
        lambda website, page_url, purpose: page,
    )

    result = research_token_candidate(db, 1, persist=True, actor="researcher")
    assert result["persisted"] is True
    assert result["companies_created"] == 0
    assert result["qualification_decisions_created"] == 0
    assert result["outreach_sent"] is False
    assert result["qualification_usable"] is False
    assert len(result["identity_candidates"]) == 1
    assert set(result["service_interest_signals"]) == {"market_making_hft", "cex_dex_liquidity", "crypto_payments"}

    saved = list_token_candidate_project_observations(db)
    assert len(saved) == 1
    assert saved[0]["qualification_usable"] == 0
    assert saved[0]["review_status"] == "UNREVIEWED"
    connection = sqlite3.connect(db)
    assert connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0
    event = connection.execute("SELECT action FROM audit_events").fetchone()[0]
    assert event == "token_candidate_first_party_research_saved"
    connection.close()


def test_token_research_requires_review_and_https_project_site(tmp_path, monkeypatch):
    db = tmp_path / "bd.sqlite3"
    persist_token_candidates(db, [_candidate()], observed_at=datetime.now(timezone.utc).isoformat())
    with pytest.raises(ValueError, match="IN_REVIEW"):
        research_token_candidate(db, 1)

    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    connection = sqlite3.connect(db)
    connection.execute("UPDATE token_discovery_candidates SET project_url=? WHERE token_candidate_id=1",
                       ("http://example.org",))
    connection.commit()
    connection.close()
    monkeypatch.setattr(
        "bd_master.token_candidate_research.inspect_first_party_page",
        lambda *args, **kwargs: pytest.fail("Unsafe URL must be rejected before fetch"),
    )
    with pytest.raises(ValueError, match="HTTPS"):
        research_token_candidate(db, 1)


def test_research_requires_candidate_project_url_and_existing_candidate(tmp_path):
    db = tmp_path / "bd.sqlite3"
    persist_token_candidates(db, [_candidate()], observed_at=datetime.now(timezone.utc).isoformat())
    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    with pytest.raises(KeyError):
        research_token_candidate(db, 999)


def test_commercial_intent_separates_explicit_demand_from_capability():
    demand = analyze_commercial_intent(
        "We are seeking a market-making partner for our upcoming exchange launch. "
        "Our protocol provides crypto payments to merchants."
    )
    assert demand["market_making_hft"]["tier"] == "EXPLICIT_DEMAND_LANGUAGE"
    assert demand["market_making_hft"]["explicit_demand_count"] == 1
    assert demand["crypto_payments"]["tier"] == "CAPABILITY_OR_TOPIC_ONLY"
    assert demand["crypto_payments"]["explicit_demand_count"] == 0
    assert demand["market_making_hft"]["qualification_usable"] is False


def test_commercial_intent_negation_and_hiring_are_not_buying_signals():
    result = analyze_commercial_intent(
        "We are not looking for a liquidity provider at this time. "
        "We are hiring a market maker for our internal trading team."
    )
    liquidity = result["cex_dex_liquidity"]["evidence"]
    assert liquidity[0]["category"] == "negated_or_unavailable"
    market = result["market_making_hft"]["evidence"]
    assert any(item["category"] == "employment_signal_not_service_demand" for item in market)
    assert result["market_making_hft"]["explicit_demand_count"] == 0


def test_commercial_intent_detects_payment_integration_partnership_not_explicit_procurement():
    result = analyze_commercial_intent(
        "We invite partnerships with crypto payment providers for merchant integration."
    )
    payment = result["crypto_payments"]
    assert payment["tier"] == "PARTNERSHIP_OR_INTEGRATION_LANGUAGE"
    assert payment["partnership_or_integration_count"] == 1
    assert payment["qualification_usable"] is False


def test_commercial_intent_limits_evidence_and_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        analyze_commercial_intent("market making", max_evidence_per_pipeline=0)
    with pytest.raises(ValueError):
        analyze_commercial_intent(None)
