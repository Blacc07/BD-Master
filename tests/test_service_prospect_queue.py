from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
import bd_master.database.repository as repository_module


def _payment_payload():
    return {
        "identity_status": "VERIFIED",
        "evidence": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Official company website",
                "source_url": "https://commerce.example/about",
                "excerpt": "Example Commerce",
                "source_reliability": 0.9,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "crypto_payment_integration_intent",
                "source_name": "Official company website",
                "source_url": "https://commerce.example/payments",
                "excerpt": "Plans to integrate stablecoin payments.",
                "source_reliability": 0.9,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "operational_business",
                "source_name": "Official company website",
                "source_url": "https://commerce.example/about",
                "excerpt": "Currently serving merchants.",
                "source_reliability": 0.9,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "business_customer_or_merchant_focus",
                "source_name": "Independent industry report",
                "source_url": "https://industry.example/company/commerce",
                "excerpt": "The platform serves merchant customers.",
                "source_reliability": 0.85,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
        ],
        "commercial_metrics": {},
        "stale_evidence": [{
            "claim": "market_quality_need",
            "source_url": "https://old.example/market",
            "observed_at": "2025-01-01T00:00:00+00:00",
            "reason": "OBSERVATION_EXCEEDS_MAXIMUM_AGE",
        }],
        "stale_metrics": [{
            "metric": "expansion_and_adoption",
            "reason": "METRIC_SOURCE_EVIDENCE_STALE",
        }],
        "unavailable_sources": [{
            "source_url": "https://unavailable.example/status",
            "reason": "TIMEOUT",
        }],
    }



def test_crypto_payment_buyer_intent_recognizes_acceptance_plans_but_not_existing_activity():
    from bd_master.qualification.service_matching import (
        load_service_catalogue,
        match_services_to_prospect_evidence,
    )

    payload = _payment_payload()
    metrics = {
        "operational_maturity": 65.0,
        "crypto_payment_fit": 75.0,
        "expansion_and_adoption": 65.0,
        "ability_to_pay": 80.0,
    }
    intent = next(
        item for item in payload["evidence"]
        if item["claim"] == "crypto_payment_integration_intent"
    )
    intent["excerpt"] = "The platform wants to accept stablecoin payments."
    matches = match_services_to_prospect_evidence(
        "crypto_payments", payload["evidence"], metrics, load_service_catalogue()
    )
    assert any(item["opportunity_type"] == "crypto_payments_integration" for item in matches)

    intent["excerpt"] = "The platform already accepts stablecoin payments."
    matches = match_services_to_prospect_evidence(
        "crypto_payments", payload["evidence"], metrics, load_service_catalogue()
    )
    assert matches == []


def test_service_prospect_queue_finds_payment_buyers_without_legacy_qualification(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "prospects.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-1",
        "name": "Example Commerce",
        "website": "https://commerce.example",
        "country": "GB",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [{
        "full_name": "Alex Example",
        "role": "Head of Payments",
        "source_url": "https://commerce.example/team",
        "email": None,
    }])
    payload = _payment_payload()
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics})
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 65.0},
        "crypto_payment_fit": {"value": 75.0},
        "expansion_and_adoption": {"value": 65.0},
        "ability_to_pay": {"value": 80.0},
    })

    prospects = repo.list_service_prospect_candidates("crypto_payments")

    assert len(prospects) == 1
    prospect = prospects[0]
    assert prospect["status"] == "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW"
    assert prospect["submission_eligible"] is False
    assert prospect["outreach_authorized"] is False
    assert prospect["score_breakdown"]["ability_to_pay"] == 80.0
    assert prospect["service_id"] == "crypto-payment-infrastructure"
    assert prospect["opportunity_type"] == "crypto_payments_integration"
    assert prospect["service_name"] == "Crypto Payment Infrastructure"
    assert len(prospect["opportunity_id"]) == 64
    assert prospect["evidence"]
    assert any(item["claim"] == "crypto_payment_integration_intent" for item in prospect["evidence"])
    assert prospect["evidence_dispositions"]
    assert all(item["disposition"] == "unclassified" for item in prospect["evidence_dispositions"])
    assert all(item["source_url"].startswith("https://") for item in prospect["evidence"])
    assert all(item.get("observed_at") for item in prospect["evidence"])
    assert prospect["stale_evidence"][0]["reason"] == "OBSERVATION_EXCEEDS_MAXIMUM_AGE"
    assert prospect["stale_metrics"][0]["reason"] == "METRIC_SOURCE_EVIDENCE_STALE"
    assert prospect["unavailable_sources"][0]["reason"] == "TIMEOUT"
    assert prospect["service_recommendations"][0]["service_id"] == "crypto-payment-infrastructure"
    assert prospect["decision_maker_count"] == 1
    assert prospect["contact_research_status"] == "VERIFIED_PUBLIC_CONTACTS_AVAILABLE"
    ranked_contact = prospect["service_recommendations"][0]["pitch_brief"]["decision_maker"]["contacts"][0]
    assert ranked_contact["role"] == "Head of Payments"
    assert ranked_contact["service_role_alignment"] == "HIGH"
    assert ranked_contact["buying_authority_established"] is False


def test_internal_hft_hiring_is_not_treated_as_paid_hft_buyer_intent(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "internal-hft-build.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-internal-hft",
        "name": "Internal Trading Venue",
        "website": "https://venue.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Official company website",
                "source_url": "https://venue.example/about",
                "excerpt": "Internal Trading Venue operates a digital-asset trading platform.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "institutional_or_professional_presence",
                "source_name": "Independent industry profile",
                "source_url": "https://research.example/venue",
                "excerpt": "The company serves professional digital-asset traders.",
                "source_reliability": 0.85,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "buying_signals",
                "source_name": "Official careers page",
                "source_url": "https://venue.example/careers",
                "excerpt": "Hiring a low-latency engineer to build our internal HFT infrastructure.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "buying_signals": {"value": 90.0},
        "professional_maturity": {"value": 90.0},
        "commercial_capacity": {"value": 90.0},
    })

    assert repo.list_service_prospect_candidates("market_making_hft") == []


def test_service_prospect_queue_does_not_match_existing_provider_without_buyer_intent(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "prospects.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-1", "name": "Existing Provider",
        "website": "https://provider.example", "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = _payment_payload()
    payload["evidence"] = [
        item for item in payload["evidence"]
        if item["claim"] != "crypto_payment_integration_intent"
    ]
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda *args: payload)
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 65.0},
        "crypto_payment_fit": {"value": 75.0},
        "expansion_and_adoption": {"value": 65.0},
    })

    assert repo.list_service_prospect_candidates("crypto_payments") == []


def test_service_prospects_cli_exports_candidate_queue(monkeypatch, tmp_path, capsys):
    import json
    from bd_master import __main__ as cli

    class FakeRepository:
        def list_companies(self):
            return [{"company_id": "co-1"}, {"company_id": "co-2"}]

        def list_submissions(self, pipeline):
            assert pipeline == "crypto_payments"
            return [{"company_id": "co-qualified"}]

        def save_service_prospect_opportunities(self, prospects):
            return len(prospects)

        def list_service_prospect_candidates(self, pipeline, *, diagnostics=None):
            assert pipeline == "crypto_payments"
            if diagnostics is not None:
                diagnostics.update({"pipeline_evaluations_attempted": 2, "identity_unverified": 0, "no_service_match": 1, "processing_errors": []})
            return [{
                "company_id": "co-1",
                "name": "Example Commerce",
                "pipeline": pipeline,
                "opportunity_type": "crypto_payments_integration",
                "status": "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
                "submission_eligible": False,
                "outreach_authorized": False,
                "contacts": [],
                "contact_research_status": "DECISION_MAKER_RESEARCH_REQUIRED",
                "service_recommendations": [{"service_id": "crypto-payment-infrastructure"}],
            }]

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    destination = tmp_path / "service-prospects.csv"
    cli.main([
        "service-prospects", "--pipeline", "crypto_payments",
        "--export-csv", str(destination),
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["exported"] is True
    assert result["run_status"] == "COMPLETED"
    assert result["discovery_diagnostics"]["pipeline_evaluations_attempted"] == 2
    assert result["discovery_diagnostics"]["processing_errors"] == []
    assert result["companies_scanned"] == 2
    assert result["qualified_submission_count"] == 1
    assert result["service_prospect_candidate_count"] == 1
    assert result["service_prospect_company_count"] == 1
    assert result["companies_without_service_match"] == 1
    assert result["opportunity_type_counts"] == {"crypto_payments_integration": 1}
    assert result["contact_research_status_counts"] == {"DECISION_MAKER_RESEARCH_REQUIRED": 1}
    assert result["csv_opportunity_count"] == 1
    assert result["outreach_sent"] is False
    assert result["outreach_authorized"] is False
    assert "not necessarily rejected" in result["qualification_note"]
    assert destination.exists()


def test_service_prospects_parser_supports_pipeline_filter():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "service-prospects", "--pipeline", "market_making_hft",
    ])
    assert args.command == "service-prospects"
    assert args.pipeline == "market_making_hft"


def test_service_prospect_queue_finds_cex_dex_liquidity_buyer_without_hft_activity(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "liquidity-prospects.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-2",
        "name": "Example Protocol",
        "website": "https://protocol.example",
        "country": "CH",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Official company website",
                "source_url": "https://protocol.example/about",
                "excerpt": "Example Protocol",
                "source_reliability": 0.9,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "market_quality_need",
                "source_name": "Independent market report",
                "source_url": "https://markets.example/reports/protocol",
                "excerpt": "The token has shallow order books and fragmented liquidity.",
                "source_reliability": 0.85,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "buying_signals",
                "source_name": "Official company announcement",
                "source_url": "https://protocol.example/news/liquidity-partners",
                "excerpt": "The project is seeking liquidity partners for additional exchange listings.",
                "source_reliability": 0.9,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
        ],
        "commercial_metrics": {},
    }
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics})
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "market_quality_need": {"value": 70.0},
        "buying_signals": {"value": 80.0},
    })

    prospects = repo.list_service_prospect_candidates("market_making_hft")

    assert len(prospects) == 2
    assert {item["opportunity_type"] for item in prospects} == {
        "cex_dex_liquidity", "market_making",
    }
    assert {item["service_id"] for item in prospects} == {
        "cex-dex-liquidity-management", "hft-market-making",
    }
    assert all(item["submission_eligible"] is False for item in prospects)
    assert all(item["outreach_authorized"] is False for item in prospects)


def test_service_contact_ranking_is_specific_and_never_claims_buying_authority():
    from bd_master.qualification.service_matching import rank_service_contacts

    contacts = [
        {"full_name": "Alex Example", "role": "Head of Payments", "source_url": "https://example.com/team"},
        {"full_name": "Sam Example", "role": "Community Manager", "source_url": "https://example.com/team"},
    ]
    ranked = rank_service_contacts("crypto-payment-infrastructure", contacts)
    assert ranked[0]["full_name"] == "Alex Example"
    assert ranked[0]["service_role_alignment"] == "HIGH"
    assert ranked[1]["service_role_alignment"] == "UNRANKED"
    assert all(item["buying_authority_established"] is False for item in ranked)


def test_company_with_two_service_fits_emits_two_distinct_opportunities(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "multi-service.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-multi",
        "name": "Multi-service Protocol",
        "website": "https://multi.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [{
            "claim": "buying_signals",
            "source_url": "https://multi.example/announcements",
            "source_reliability": 0.9,
        }],
        "commercial_metrics": {},
    }
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda *args: payload)
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {})
    recommendations = [
        {"service_id": "hft-market-making", "service_name": "HFT & Market Making",
         "opportunity_type": "hft", "matched_claims": ["hft_activity"], "matched_metrics": {},
         "pitch_brief": {"decision_maker": {}}},
        {"service_id": "hft-market-making", "service_name": "HFT & Market Making",
         "opportunity_type": "market_making", "matched_claims": ["market_making_activity"], "matched_metrics": {},
         "pitch_brief": {"decision_maker": {}}},
        {"service_id": "cex-dex-liquidity-management", "service_name": "CEX/DEX Liquidity Management",
         "opportunity_type": "cex_dex_liquidity", "matched_claims": ["buying_signals"], "matched_metrics": {},
         "pitch_brief": {"decision_maker": {}}},
    ]
    monkeypatch.setattr(
        repository_module, "match_services_to_prospect_evidence",
        lambda *args: recommendations,
    )

    opportunities = repo.list_service_prospect_candidates("market_making_hft")

    assert len(opportunities) == 3
    assert len({item["company_id"] for item in opportunities}) == 1
    assert len({item["opportunity_id"] for item in opportunities}) == 3
    assert {item["service_id"] for item in opportunities} == {
        "hft-market-making", "cex-dex-liquidity-management",
    }
    assert {item["opportunity_type"] for item in opportunities} == {
        "hft", "market_making", "cex_dex_liquidity",
    }
    assert all(item["submission_eligible"] is False for item in opportunities)
    assert all(item["outreach_authorized"] is False for item in opportunities)


def test_service_prospect_opportunities_persist_idempotently_with_audit(tmp_path):
    import sqlite3

    repo = SQLiteRepository(tmp_path / "persisted-prospects.sqlite3")
    repo.save_company(Company(
        company_id="co-persist", name="Persistent Protocol",
        website="https://persistent.example",
    ))
    opportunity_id = __import__("hashlib").sha256(
        b"co-persist:cex-dex-liquidity-management:cex_dex_liquidity"
    ).hexdigest()
    prospect = {
        "opportunity_id": opportunity_id,
        "company_id": "co-persist",
        "pipeline": "market_making_hft",
        "service_id": "cex-dex-liquidity-management",
        "opportunity_type": "cex_dex_liquidity",
        "status": "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
        "submission_eligible": False,
        "outreach_authorized": False,
        "evidence_confidence": 88.0,
        "reviewed_evidence_count": 3,
        "score_breakdown": {"buying_signals": {"value": 80.0}},
        "service_recommendation": {
            "service_id": "cex-dex-liquidity-management",
            "evidence_dispositions": [{
                "claim": "buying_signals",
                "source_url": "https://venue.example/market-maker-program",
                "source_name": "Official venue programme",
                "excerpt": "We invite professional market makers to apply.",
                "observed_at": "2026-12-27T10:00:00+00:00",
                "source_reliability": 0.95,
                "disposition": "partner_channel",
            }],
        },
        "excluded_evidence": [{
            "claim": "buying_signals",
            "source_url": "https://venue.example/market-maker-program",
            "source_name": "Official venue programme",
            "excerpt": "We invite professional market makers to apply.",
            "observed_at": "2026-12-27T10:00:00+00:00",
            "source_reliability": 0.95,
        }],
        "stale_evidence": [{"claim": "buying_signals", "reason": "OBSERVATION_EXCEEDS_MAXIMUM_AGE"}],
        "stale_metrics": [{"metric": "buying_signals", "reason": "METRIC_SOURCE_EVIDENCE_STALE"}],
        "unavailable_sources": [{"source_url": "https://source.example", "reason": "TIMEOUT"}],
        "contacts": [],
    }

    assert repo.save_service_prospect_opportunities([prospect]) == 1
    with sqlite3.connect(tmp_path / "persisted-prospects.sqlite3") as connection:
        first_seen = connection.execute(
            "SELECT first_seen_at FROM service_prospect_opportunities WHERE opportunity_id=?",
            (opportunity_id,),
        ).fetchone()[0]
    assert repo.save_service_prospect_opportunities([prospect]) == 1
    prospect["evidence_confidence"] = 91.0
    assert repo.save_service_prospect_opportunities([prospect]) == 1
    with sqlite3.connect(tmp_path / "persisted-prospects.sqlite3") as connection:
        row = connection.execute(
            "SELECT status,first_seen_at,last_seen_at,evidence_confidence,recommendation_json FROM service_prospect_opportunities WHERE opportunity_id=?",
            (opportunity_id,),
        ).fetchone()
        discovered_count = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE entity_id=? AND action='service_prospect_opportunity_discovered'",
            (opportunity_id,),
        ).fetchone()[0]
        refreshed_count = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE entity_id=? AND action='service_prospect_opportunity_refreshed'",
            (opportunity_id,),
        ).fetchone()[0]
    assert row[0] == "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW"
    assert row[1] == first_seen
    assert row[2] >= first_seen
    assert row[3] == 91.0
    import json
    stored_recommendation = json.loads(row[4])
    assert stored_recommendation["research_context"]["stale_evidence"][0]["reason"] == "OBSERVATION_EXCEEDS_MAXIMUM_AGE"
    assert stored_recommendation["research_context"]["stale_metrics"][0]["reason"] == "METRIC_SOURCE_EVIDENCE_STALE"
    assert stored_recommendation["evidence_dispositions"][0]["disposition"] == "partner_channel"
    assert stored_recommendation["evidence_dispositions"][0]["excerpt"] == "We invite professional market makers to apply."
    assert stored_recommendation["excluded_evidence"][0]["source_url"] == "https://venue.example/market-maker-program"
    assert stored_recommendation["excluded_evidence"][0]["observed_at"] == "2026-12-27T10:00:00+00:00"
    assert stored_recommendation["research_context"]["unavailable_sources"][0]["reason"] == "TIMEOUT"
    assert discovered_count == 1
    assert refreshed_count == 1


def test_service_prospect_persistence_rejects_pipeline_service_mismatch(tmp_path):
    repo = SQLiteRepository(tmp_path / "invalid-prospect.sqlite3")
    invalid = {
        "opportunity_id": "wrong",
        "company_id": "co",
        "pipeline": "crypto_payments",
        "service_id": "cex-dex-liquidity-management",
        "submission_eligible": False,
        "outreach_authorized": False,
        "evidence_confidence": 80,
        "reviewed_evidence_count": 1,
    }
    import pytest
    with pytest.raises(ValueError, match="identity, service, opportunity type, or pipeline"):
        repo.save_service_prospect_opportunities([invalid])


def test_buyer_role_ranking_covers_all_three_service_lines():
    from bd_master.qualification.service_matching import rank_service_contacts

    cases = {
        "hft-market-making": "Head of Trading",
        "cex-dex-liquidity-management": "Head of Liquidity",
        "crypto-payment-infrastructure": "Head of Payments",
    }
    for service_id, role in cases.items():
        ranked = rank_service_contacts(service_id, [{
            "full_name": "Jordan Example",
            "role": role,
            "source_url": "https://company.example/team",
        }])
        assert ranked[0]["service_role_alignment"] == "HIGH"
        assert ranked[0]["buying_authority_established"] is False


def test_service_prospect_exposes_unreviewed_public_contacts_without_promoting_them(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "pending-contacts.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-pending",
        "name": "Example Commerce",
        "website": "https://commerce.example",
        "country": "GB",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    monkeypatch.setattr(repo, "list_public_contact_candidates", lambda company_id: [{
        "candidate_id": 17,
        "full_name": "Taylor Example",
        "role": "Head of Payments",
        "source_url": "https://commerce.example/team",
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }])
    payload = _payment_payload()
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics})
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 65.0},
        "crypto_payment_fit": {"value": 75.0},
        "expansion_and_adoption": {"value": 65.0},
    })

    prospects = repo.list_service_prospect_candidates("crypto_payments")

    assert len(prospects) == 1
    prospect = prospects[0]
    assert prospect["decision_maker_count"] == 0
    assert prospect["decision_maker_candidate_count"] == 1
    assert prospect["contact_research_status"] == "PUBLIC_CONTACT_CANDIDATES_AWAITING_REVIEW"
    assert prospect["decision_maker_candidates"][0]["candidate_id"] == 17
    assert prospect["decision_maker_candidates"][0]["service_role_alignment"] == "HIGH"
    assert prospect["decision_maker_candidates"][0]["review_status"] == "UNREVIEWED"
    assert prospect["outreach_authorized"] is False


def test_bounded_contact_research_uses_official_team_page_and_persists_candidates_only(monkeypatch):
    from bd_master import __main__ as cli

    class FakeRepository:
        def __init__(self):
            self.saved = []

        def list_contacts(self, company_id):
            return []

        def list_public_contact_candidates(self, company_id):
            return []

        def save_public_contact_candidates(self, company_id, result):
            self.saved.append((company_id, result))
            return result["candidate_count"]

    repo = FakeRepository()
    calls = []
    monkeypatch.setattr(cli, "discover_first_party_research_links", lambda website, max_candidates: {
        "candidate_urls": {"decision_makers": [{"url": website + "/team", "match_score": 3}]}
    })
    monkeypatch.setattr(cli, "discover_public_people", lambda **kwargs: {
        "record_type": "PUBLIC_DECISION_MAKER_CANDIDATES",
        "persisted": False,
        "qualification_effect": "NONE",
        "candidate_count": 1,
        "candidates": [{"full_name": "Taylor Example", "role": "Head of Payments"}],
        **kwargs,
    })
    result = cli._research_public_contacts_for_service_prospects(repo, [{
        "company_id": "co-1",
        "name": "Example Commerce",
        "website": "https://commerce.example",
    }], max_companies=1)

    assert result["companies_researched"] == 1
    assert result["candidates_saved"] == 1
    assert result["safety"]["official_domain_only"] is True
    assert result["safety"]["contacts_promoted"] == 0
    assert result["safety"]["outreach_authorized"] is False
    assert repo.saved[0][0] == "co-1"


def test_bounded_contact_research_skips_existing_contact_candidates(monkeypatch):
    from bd_master import __main__ as cli

    class FakeRepository:
        def list_contacts(self, company_id):
            return []

        def list_public_contact_candidates(self, company_id):
            return [{"candidate_id": 9, "review_status": "UNREVIEWED"}]

    def unexpected(*args, **kwargs):
        raise AssertionError("No source fetch should occur when candidates already exist")

    monkeypatch.setattr(cli, "discover_first_party_research_links", unexpected)
    result = cli._research_public_contacts_for_service_prospects(FakeRepository(), [{
        "company_id": "co-1", "name": "Example", "website": "https://example.com",
    }], max_companies=1)
    assert result["companies_skipped"] == 1
    assert result["companies_researched"] == 0


def test_service_prospects_parser_supports_bounded_contact_research():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "service-prospects", "--research-contacts", "--max-contact-companies", "7",
    ])
    assert args.research_contacts is True
    assert args.max_contact_companies == 7


def test_hft_and_market_making_use_distinct_buyer_role_rankings():
    from bd_master.qualification.service_matching import rank_service_contacts

    hft = rank_service_contacts("hft-market-making", [
        {"full_name": "Alex Quant", "role": "Head of Quantitative Research", "source_url": "https://firm.example/team"},
        {"full_name": "Sam Listings", "role": "Head of Listings", "source_url": "https://firm.example/team"},
    ], "hft")
    market_making = rank_service_contacts("hft-market-making", [
        {"full_name": "Alex Quant", "role": "Head of Quantitative Research", "source_url": "https://firm.example/team"},
        {"full_name": "Sam Listings", "role": "Head of Listings", "source_url": "https://firm.example/team"},
    ], "market_making")

    assert hft[0]["full_name"] == "Alex Quant"
    assert hft[0]["service_role_alignment"] == "HIGH"
    assert market_making[0]["full_name"] == "Sam Listings"
    assert market_making[0]["service_role_alignment"] == "HIGH"
    assert all(item["buying_authority_established"] is False for item in hft + market_making)


def test_hft_buyer_side_signal_finds_firms_seeking_external_hft_capability():
    from bd_master.qualification.service_matching import (
        load_service_catalogue,
        match_services_to_prospect_evidence,
    )

    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://quant.example/about",
            "excerpt": "Example Quant operates a digital-asset trading business.",
        },
        {
            "claim": "buying_signals",
            "source_url": "https://quant.example/careers",
            "excerpt": "We intend to engage an external low-latency execution provider for our trading infrastructure.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://independent-research.example/coverage/example-quant",
            "excerpt": "Example Quant is an institutional digital-asset trading firm.",
        },
    ]

    matches = match_services_to_prospect_evidence(
        "market_making_hft",
        evidence,
        {"buying_signals": 82.0, "professional_maturity": 76.0,
         "commercial_capacity": 72.0},
        load_service_catalogue(),
    )

    hft = [item for item in matches if item["opportunity_type"] == "hft"]
    assert len(hft) == 1
    assert hft[0]["service_id"] == "hft-market-making"
    assert hft[0]["service_fit_score"] == 76.7
    assert "buying_signals" in hft[0]["matched_claims"]
    assert len(hft[0]["independent_required_source_groups"]) >= 2


def test_hft_activity_alone_does_not_create_a_buyer_prospect():
    from bd_master.qualification.service_matching import (
        load_service_catalogue,
        match_services_to_prospect_evidence,
    )

    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://quant.example/about",
            "excerpt": "Example Quant operates a digital-asset trading business.",
        },
        {
            "claim": "hft_activity",
            "source_url": "https://quant.example/about",
            "excerpt": "Example Quant operates high-frequency trading strategies.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://independent-research.example/coverage/example-quant",
            "excerpt": "Example Quant is an institutional digital-asset trading firm.",
        },
    ]

    matches = match_services_to_prospect_evidence(
        "market_making_hft",
        evidence,
        {"buying_signals": 90.0, "professional_maturity": 90.0,
         "commercial_capacity": 90.0},
        load_service_catalogue(),
    )

    assert not [item for item in matches if item["service_id"] == "hft-market-making"]



def test_service_prospect_queue_reports_company_pipeline_processing_errors(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "diagnostics.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [
        {"company_id": "co-bad", "name": "Bad Record", "website": "https://bad.example"},
        {"company_id": "co-unverified", "name": "Unverified", "website": "https://unverified.example"},
    ])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})

    def payload_for_company(_repo, company_id, _pipeline, _metrics):
        if company_id == "co-bad":
            raise ValueError("malformed reviewed evidence")
        return {"identity_status": "UNVERIFIED", "evidence": [], "commercial_metrics": {}}

    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", payload_for_company)
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {})
    diagnostics = {}

    assert repo.list_service_prospect_candidates("crypto_payments", diagnostics=diagnostics) == []
    assert diagnostics["pipeline_evaluations_attempted"] == 2
    assert diagnostics["identity_unverified"] == 1
    assert diagnostics["no_service_match"] == 0
    assert diagnostics["processing_errors"] == [{
        "company_id": "co-bad",
        "pipeline": "crypto_payments",
        "error_type": "ValueError",
    }]



def test_service_prospect_csv_exports_stale_and_unavailable_research_context(tmp_path):
    import csv
    from bd_master.exports.submission_export import export_submissions

    destination = tmp_path / "prospects.csv"
    export_submissions([{
        "opportunity_id": "op-1",
        "excluded_evidence": [{
            "claim": "buying_signals",
            "source_url": "https://venue.example/market-maker-program",
            "excerpt": "We invite professional market makers to apply.",
        }],
        "stale_evidence": [{"claim": "buying_signals", "reason": "OBSERVATION_EXCEEDS_MAXIMUM_AGE"}],
        "stale_metrics": [{"metric": "buying_signals", "reason": "METRIC_SOURCE_EVIDENCE_STALE"}],
        "unavailable_sources": [{"source_url": "https://source.example", "reason": "TIMEOUT"}],
    }], destination)

    with destination.open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert "OBSERVATION_EXCEEDS_MAXIMUM_AGE" in row["stale_evidence_json"]
    assert "METRIC_SOURCE_EVIDENCE_STALE" in row["stale_metrics_json"]
    assert "TIMEOUT" in row["unavailable_sources_json"]
    assert "excluded_evidence_json" in row
    assert "market-maker-program" in row["excluded_evidence_json"]


def test_liquidity_wording_does_not_suppress_separate_payment_intent_claim(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "mixed-signals.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-mixed",
        "name": "Venue Example",
        "website": "https://venue.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    payload = _payment_payload()
    intent = next(item for item in payload["evidence"] if item["claim"] == "crypto_payment_integration_intent")
    intent["excerpt"] = (
        "We plan to integrate stablecoin payments and are seeking professional market makers globally."
    )
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics})
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 65.0},
        "crypto_payment_fit": {"value": 75.0},
        "expansion_and_adoption": {"value": 65.0},
        "ability_to_pay": {"value": 80.0},
    })

    prospects = repo.list_service_prospect_candidates("crypto_payments")
    assert len(prospects) == 1
    assert prospects[0]["service_id"] == "crypto-payment-infrastructure"
    assert next(item for item in prospects[0]["evidence_dispositions"] if item["claim"] == "crypto_payment_integration_intent")["disposition"] == "unclassified"


def test_excluded_liquidity_partner_signal_remains_auditable_beside_independent_hft_need(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "hft-mixed-signals.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-hft-mixed",
        "name": "Trading Venue Example",
        "website": "https://venue.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Official company website",
                "source_url": "https://venue.example/about",
                "excerpt": "Trading Venue Example operates a digital-asset venue.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "institutional_or_professional_presence",
                "source_name": "Independent industry profile",
                "source_url": "https://research.example/venue-profile",
                "excerpt": "The company serves professional digital-asset traders.",
                "source_reliability": 0.85,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "buying_signals",
                "source_name": "Official venue programme",
                "source_url": "https://venue.example/market-maker-program",
                "excerpt": "We are actively seeking professional market makers globally.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
            {
                "claim": "buying_signals",
                "source_name": "Official careers page",
                "source_url": "https://venue.example/careers",
                "excerpt": "Seeking low-latency execution infrastructure providers.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-27T10:00:00+00:00",
            },
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "buying_signals": {"value": 80.0},
        "professional_maturity": {"value": 75.0},
        "commercial_capacity": {"value": 70.0},
    })

    prospects = repo.list_service_prospect_candidates("market_making_hft")
    hft = next(item for item in prospects if item["opportunity_type"] == "hft")
    assert hft["service_id"] == "hft-market-making"
    assert hft["excluded_evidence"][0]["excerpt"] == (
        "We are actively seeking professional market makers globally."
    )
    partner_disposition = next(
        item for item in hft["evidence_dispositions"]
        if item["source_url"] == "https://venue.example/market-maker-program"
    )
    assert partner_disposition["disposition"] == "partner_channel"
    assert any(item["excerpt"] == "Seeking low-latency execution infrastructure providers."
               for item in hft["evidence"])


def test_circle_alliance_payment_integration_candidate_is_labeled_partner_channel(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "payment-partner-channel.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-payment-partner",
        "name": "KG Financial",
        "website": "https://kgfinancial.example",
        "country": "KR",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    payload = _payment_payload()
    intent = next(item for item in payload["evidence"] if item["claim"] == "crypto_payment_integration_intent")
    intent["excerpt"] = (
        "KG Financial joined the Circle Alliance Program and plans to develop "
        "stablecoin-based domestic payment services, connecting the global "
        "stablecoin network with its existing mobile payment and PG infrastructure."
    )
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 75.0},
        "crypto_payment_fit": {"value": 82.0},
        "expansion_and_adoption": {"value": 75.0},
        "ability_to_pay": {"value": 78.0},
    })

    prospects = repo.list_service_prospect_candidates("crypto_payments")
    assert len(prospects) == 1
    candidate = prospects[0]
    assert candidate["service_id"] == "crypto-payment-infrastructure"
    payment_disposition = next(
        item for item in candidate["evidence_dispositions"]
        if item["claim"] == "crypto_payment_integration_intent"
    )
    assert payment_disposition["disposition"] == "partner_channel"
    assert candidate["submission_eligible"] is False
    assert candidate["outreach_authorized"] is False


def test_existing_stablecoin_payment_provider_is_not_a_payment_buyer(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "payment-provider-activity.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-payment-provider",
        "name": "Existing Payment Provider",
        "website": "https://provider.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    payload = _payment_payload()
    intent = next(item for item in payload["evidence"] if item["claim"] == "crypto_payment_integration_intent")
    intent["excerpt"] = "We provide stablecoin payment processing to merchants."
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 75.0},
        "crypto_payment_fit": {"value": 82.0},
        "expansion_and_adoption": {"value": 75.0},
        "ability_to_pay": {"value": 78.0},
    })

    assert repo.list_service_prospect_candidates("crypto_payments") == []


def test_partner_channel_excerpt_is_not_treated_as_crypto_payment_buyer_intent(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "partner-channel.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-channel",
        "name": "Venue Example",
        "website": "https://venue.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    payload = _payment_payload()
    intent = next(item for item in payload["evidence"] if item["claim"] == "crypto_payment_integration_intent")
    intent["excerpt"] = "We are actively seeking professional market makers globally."
    monkeypatch.setattr(repository_module, "build_reviewed_evidence_payload", lambda *args: payload)
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 65.0},
        "crypto_payment_fit": {"value": 75.0},
        "expansion_and_adoption": {"value": 65.0},
        "ability_to_pay": {"value": 80.0},
    })

    assert repo.list_service_prospect_candidates("crypto_payments") == []


def test_existing_market_maker_renewal_is_not_a_new_paid_buyer(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "market-maker-renewal.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-existing-market-maker",
        "name": "dYdX",
        "website": "https://dydx.exchange",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: [])
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Official dYdX grants registry",
                "source_url": "https://www.dydxgrants.com/funded-grants",
                "excerpt": "dYdX operates a digital-asset trading protocol.",
                "source_reliability": 0.95,
                "observed_at": "2026-12-28T00:00:00+00:00",
            },
            {
                "claim": "institutional_or_professional_presence",
                "source_name": "Independent industry profile",
                "source_url": "https://research.example/dydx",
                "excerpt": "The company operates a professional digital-asset derivatives venue.",
                "source_reliability": 0.85,
                "observed_at": "2026-12-28T00:00:00+00:00",
            },
            {
                "claim": "buying_signals",
                "source_name": "Official dYdX grants registry",
                "source_url": "https://www.dydxgrants.com/funded-grants",
                "excerpt": (
                    "Our existing DYDX Market Maker agreement with Pulsar expired in April. "
                    "This grant renews our loan-option agreement for an additional 12 months."
                ),
                "source_reliability": 0.95,
                "observed_at": "2026-12-28T00:00:00+00:00",
            },
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "buying_signals": {"value": 90.0},
        "professional_maturity": {"value": 90.0},
        "commercial_capacity": {"value": 90.0},
    })

    assert repo.list_service_prospect_candidates("market_making_hft") == []


def test_existing_payment_provider_with_separate_supplier_rfp_remains_review_candidate(monkeypatch, tmp_path):
    repo = SQLiteRepository(tmp_path / "provider-with-procurement.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [{
        "company_id": "co-provider-procurement",
        "name": "Provider Seeking Processor",
        "website": "https://provider.example",
        "country": "US",
    }])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: {})
    payload = _payment_payload()
    intent = next(
        item for item in payload["evidence"]
        if item["claim"] == "crypto_payment_integration_intent"
    )
    intent["excerpt"] = (
        "We provide stablecoin payment processing to merchants and are seeking "
        "an external stablecoin payment processor for our new platform."
    )
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, metrics: {**payload, "commercial_metrics": metrics},
    )
    monkeypatch.setattr(repository_module, "build_automated_commercial_metrics", lambda *args: {
        "operational_maturity": {"value": 75.0},
        "crypto_payment_fit": {"value": 82.0},
        "expansion_and_adoption": {"value": 75.0},
        "ability_to_pay": {"value": 78.0},
    })

    candidates = repo.list_service_prospect_candidates("crypto_payments")
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["service_id"] == "crypto-payment-infrastructure"
    assert candidate["submission_eligible"] is False
    assert candidate["outreach_authorized"] is False
    disposition = next(
        item for item in candidate["evidence_dispositions"]
        if item["claim"] == "crypto_payment_integration_intent"
    )
    assert disposition["disposition"] == "unclassified"


def test_service_prospects_parser_accepts_four_opportunity_types():
    from bd_master import __main__ as cli

    for opportunity_type in (
        "hft", "market_making", "cex_dex_liquidity", "crypto_payments_integration",
    ):
        args = cli.build_parser().parse_args([
            "service-prospects", "--opportunity-type", opportunity_type,
        ])
        assert args.opportunity_type == opportunity_type


def test_opportunity_type_filter_preserves_only_exact_matching_records():
    from bd_master.__main__ import _filter_opportunity_type

    records = [
        {"company_id": "co-1", "opportunity_type": "market_making"},
        {"company_id": "co-1", "opportunity_type": "hft"},
        {"company_id": "co-2", "opportunity_type": "cex_dex_liquidity"},
        {"company_id": "co-3", "opportunity_type": "crypto_payments_integration"},
    ]
    assert [item["opportunity_type"] for item in _filter_opportunity_type(records, "hft")] == ["hft"]
    assert _filter_opportunity_type(records, None) == records
