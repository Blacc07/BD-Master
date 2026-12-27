from bd_master.database.repository import SQLiteRepository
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
    }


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
    })

    prospects = repo.list_service_prospect_candidates("crypto_payments")

    assert len(prospects) == 1
    prospect = prospects[0]
    assert prospect["status"] == "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW"
    assert prospect["submission_eligible"] is False
    assert prospect["outreach_authorized"] is False
    assert prospect["service_recommendations"][0]["service_id"] == "crypto-payment-infrastructure"
    assert prospect["decision_maker_count"] == 1
    assert prospect["service_recommendations"][0]["pitch_brief"]["decision_maker"]["contacts"][0]["role"] == "Head of Payments"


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
        def list_service_prospect_candidates(self, pipeline):
            assert pipeline == "crypto_payments"
            return [{
                "company_id": "co-1",
                "name": "Example Commerce",
                "pipeline": pipeline,
                "status": "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
                "submission_eligible": False,
                "outreach_authorized": False,
                "contacts": [],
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
    assert result["prospect_count"] == 1
    assert result["outreach_authorized"] is False
    assert destination.exists()


def test_service_prospects_parser_supports_pipeline_filter():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "service-prospects", "--pipeline", "market_making_hft",
    ])
    assert args.command == "service-prospects"
    assert args.pipeline == "market_making_hft"
