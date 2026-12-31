import csv

from bd_master.exports.submission_export import export_submissions


def test_submission_export_includes_qualified_company_and_approved_contacts(tmp_path):
    destination = tmp_path / "exports" / "qualified.csv"
    submissions = [{
        "company_id": "co-1",
        "name": "Example Market Maker",
        "website": "https://example.com",
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "opportunity_score": 82.5,
        "evidence_confidence": 91.0,
        "evaluated_at": "2026-12-23T10:00:00+00:00",
        "decision_maker_count": 1,
        "contacts": [{
            "full_name": "Alex Example",
            "role": "Head of Trading",
            "source_url": "https://example.com/team",
            "email": "alex@example.com",
            "publicly_listed": True,
        }],
    }]

    result = export_submissions(submissions, destination)

    assert result == destination
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["company_name"] == "Example Market Maker"
    assert rows[0]["pipeline"] == "market_making_hft"
    assert rows[0]["decision_maker_count"] == "1"
    assert "Alex Example" in rows[0]["decision_makers_json"]
    assert rows[0]["service_recommendations_json"] == "[]"


def test_submission_export_creates_header_for_empty_list(tmp_path):
    destination = tmp_path / "empty.csv"
    export_submissions([], destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0][0] == "opportunity_id"
    assert "company_id" in rows[0]
    assert len(rows) == 1



def test_submissions_cli_exports_latest_qualified_records(monkeypatch, tmp_path, capsys):
    import argparse
    import json
    from bd_master import __main__ as cli

    class FakeRepository:
        def list_submissions(self, pipeline):
            assert pipeline == "market_making_hft"
            return [{
                "company_id": "co-1",
                "name": "Example Market Maker",
                "pipeline": "market_making_hft",
                "decision_maker_count": 1,
                "contacts": [{"full_name": "Alex Example"}],
            }]

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    destination = tmp_path / "qualified.csv"
    args = argparse.Namespace(
        db="test.sqlite3", pipeline="market_making_hft", export_csv=str(destination),
    )
    cli._run_submissions(args)
    result = json.loads(capsys.readouterr().out)
    assert result["exported"] is True
    assert result["submission_count"] == 1
    assert result["decision_makers_exported"] == 1
    assert destination.exists()


def test_submissions_parser_supports_csv_export():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "submissions", "--pipeline", "crypto_payments", "--export-csv", "out/leads.csv",
    ])
    assert args.pipeline == "crypto_payments"
    assert args.export_csv == "out/leads.csv"


def test_submission_export_neutralizes_spreadsheet_formula_prefixes(tmp_path):
    destination = tmp_path / "untrusted.csv"
    submissions = [{
        "company_id": "co-1",
        "name": " =HYPERLINK(\"https://attacker.invalid\",\"click\")",
        "website": "https://example.com",
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "contacts": [],
    }, {
        "company_id": "co-2",
        "name": "+SUM(1,1)",
        "website": "https://example.org",
        "pipeline": "crypto_payments",
        "status": "QUALIFIED_HIGH",
        "contacts": [],
    }, {
        "company_id": "co-3",
        "name": "@SUM(1,1)",
        "website": "https://example.net",
        "pipeline": "crypto_payments",
        "status": "QUALIFIED_HIGH",
        "contacts": [],
    }]

    export_submissions(submissions, destination)

    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["company_name"].startswith("' =")
    assert rows[1]["company_name"] == "'+SUM(1,1)"
    assert rows[2]["company_name"] == "'@SUM(1,1)"
    assert submissions[0]["name"].startswith(" =")


def test_submission_export_neutralizes_control_character_formula_prefixes(tmp_path):
    destination = tmp_path / "control.csv"
    export_submissions([{
        "company_id": "co-1", "name": "\t=1+1", "contacts": [],
    }], destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["company_name"] == "'\t=1+1"


def test_submission_export_neutralizes_formula_prefixes_in_all_textual_columns(tmp_path):
    destination = tmp_path / "all-fields.csv"
    export_submissions([{
        "company_id": "co-1",
        "name": "Normal Name",
        "website": "https://example.com",
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "opportunity_score": "=1+1",
        "evidence_confidence": "+1",
        "evaluated_at": "@NOW()",
        "decision_maker_count": "-1+1",
        "contacts": [],
    }], destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["opportunity_score"] == "'=1+1"
    assert rows[0]["evidence_confidence"] == "'+1"
    assert rows[0]["evaluated_at"] == "'@NOW()"
    assert rows[0]["decision_maker_count"] == "'-1+1"


def test_submission_export_includes_service_recommendations(tmp_path):
    import json

    destination = tmp_path / "service-leads.csv"
    recommendations = [{
        "service_id": "cex-dex-liquidity-management",
        "service_name": "CEX/DEX Liquidity Management",
        "reason": "Verified listing and liquidity-provider request signals.",
        "evidence_sources": [{"source_url": "https://project.example/markets"}],
    }]
    export_submissions([{
        "company_id": "co-1",
        "name": "Example Protocol",
        "pipeline": "market_making_hft",
        "contacts": [],
        "service_recommendations": recommendations,
    }], destination)

    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert json.loads(rows[0]["service_recommendations_json"]) == recommendations


def test_service_prospect_export_includes_review_and_outreach_gates(tmp_path):
    import json

    destination = tmp_path / "prospects.csv"
    export_submissions([{
        "opportunity_id": "opp-9",
        "company_id": "co-9",
        "name": "Example Marketplace",
        "website": "https://market.example",
        "country": "SG",
        "pipeline": "crypto_payments",
        "service_id": "crypto-payment-infrastructure",
        "opportunity_type": "crypto_payments_integration",
        "service_name": "Crypto Payment Infrastructure",
        "service_recommendation": {"service_id": "crypto-payment-infrastructure"},
        "status": "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
        "submission_eligible": False,
        "outreach_authorized": False,
        "reviewed_evidence_count": 4,
        "decision_maker_count": 1,
        "decision_maker_candidate_count": 1,
        "decision_maker_candidates": [{"candidate_id": 17, "full_name": "Taylor Example", "role": "Head of Payments", "review_status": "UNREVIEWED"}],
        "contact_research_status": "PUBLIC_CONTACT_CANDIDATES_AWAITING_REVIEW",
        "contact_research_next_step": "Review candidates through the authenticated reviewer API.",
        "next_action": "Review buyer role and timing.",
        "score_breakdown": {"crypto_payment_fit": 75.0},
        "service_fit_score": 73.3,
        "service_fit_score_method": "ARITHMETIC_MEAN_OF_CONFIGURED_SERVICE_METRICS_V1; NOT A PROBABILITY",
        "contacts": [{"full_name": "Alex Example", "role": "Head of Payments"}],
        "service_recommendations": [{"service_id": "crypto-payment-infrastructure"}],
        "evidence": [{
            "claim": "crypto_payment_integration_intent",
            "source_name": "Official company page",
            "source_url": "https://market.example/payments",
            "excerpt": "Plans to integrate stablecoin payments.",
            "observed_at": "2026-12-27T09:00:00+00:00",
            "source_reliability": 0.9,
        }],
    }], destination)

    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["opportunity_id"] == "opp-9"
    assert rows[0]["service_id"] == "crypto-payment-infrastructure"
    assert rows[0]["opportunity_type"] == "crypto_payments_integration"
    assert json.loads(rows[0]["service_recommendation_json"]) == {"service_id": "crypto-payment-infrastructure"}
    assert rows[0]["country"] == "SG"
    assert rows[0]["submission_eligible"] == "False"
    assert rows[0]["outreach_authorized"] == "False"
    assert rows[0]["reviewed_evidence_count"] == "4"
    assert rows[0]["decision_maker_candidate_count"] == "1"
    assert json.loads(rows[0]["decision_maker_candidates_json"])[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["contact_research_status"] == "PUBLIC_CONTACT_CANDIDATES_AWAITING_REVIEW"
    assert rows[0]["service_fit_score"] == "73.3"
    assert rows[0]["service_fit_score_method"].endswith("NOT A PROBABILITY")
    assert rows[0]["next_action"] == "Review buyer role and timing."
    assert json.loads(rows[0]["score_breakdown_json"]) == {"crypto_payment_fit": 75.0}
    evidence = json.loads(rows[0]["matched_evidence_json"])
    assert evidence[0]["claim"] == "crypto_payment_integration_intent"
    assert evidence[0]["source_url"] == "https://market.example/payments"
    assert evidence[0]["observed_at"] == "2026-12-27T09:00:00+00:00"


def test_submission_export_preserves_evidence_disposition_audit_trail(tmp_path):
    import json

    destination = tmp_path / "dispositions.csv"
    dispositions = [{
        "claim": "buying_signals",
        "source_url": "https://venue.example/market-maker-program",
        "disposition": "partner_channel",
    }]
    export_submissions([{
        "company_id": "co-channel",
        "name": "Venue Example",
        "service_recommendation": {"evidence_dispositions": dispositions},
        "contacts": [],
    }], destination)

    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert json.loads(rows[0]["evidence_dispositions_json"]) == dispositions


def test_submission_jsonl_export_preserves_nested_evidence_and_unicode(tmp_path):
    import json
    from bd_master.exports.submission_export import export_submissions_jsonl

    destination = tmp_path / "owner" / "qualified.jsonl"
    submissions = [{
        "company_id": "co-1",
        "name": "Éxample Liquidity",
        "pipeline": "market_making_hft",
        "opportunity_score": 84.5,
        "evidence": [{"source_url": "https://example.com/markets", "claim": "market_activity"}],
        "contacts": [{"full_name": "Ada Example", "role": "Head of Trading"}],
        "outreach_authorized": False,
    }, {
        "company_id": "co-2",
        "name": "Stablecoin Payments Co",
        "pipeline": "crypto_payments",
        "evidence": [],
        "contacts": [],
        "outreach_authorized": False,
    }]

    assert export_submissions_jsonl(submissions, destination) == destination
    lines = destination.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line) for line in lines] == submissions
    assert "Éxample Liquidity" in lines[0]


def test_submission_jsonl_export_writes_empty_file_for_empty_pool(tmp_path):
    from bd_master.exports.submission_export import export_submissions_jsonl

    destination = tmp_path / "empty.jsonl"
    export_submissions_jsonl([], destination)
    assert destination.read_text(encoding="utf-8") == ""


def test_submission_jsonl_export_rejects_non_json_and_non_finite_values_without_replacing_target(tmp_path):
    import pytest
    from bd_master.exports.submission_export import export_submissions_jsonl

    destination = tmp_path / "leads.jsonl"
    destination.write_text("previous-complete-export\\n", encoding="utf-8")
    with pytest.raises(ValueError, match="valid finite JSON"):
        export_submissions_jsonl([{"name": "Bad", "score": float("nan")}], destination)
    assert destination.read_text(encoding="utf-8") == "previous-complete-export\\n"


def test_submissions_cli_exports_jsonl_without_sending(monkeypatch, tmp_path, capsys):
    import argparse
    import json
    from bd_master import __main__ as cli

    class FakeRepository:
        def list_submissions(self, pipeline):
            return [{"company_id": "co-1", "name": "Example", "decision_maker_count": 0}]

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    destination = tmp_path / "owner" / "leads.jsonl"
    cli._run_submissions(argparse.Namespace(
        db="test.sqlite3", pipeline=None, export_csv=None, export_jsonl=str(destination),
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["jsonl_path"] == str(destination)
    assert result["outreach_sent"] is False
    assert json.loads(destination.read_text(encoding="utf-8"))["company_id"] == "co-1"


def test_submissions_parser_supports_jsonl_handoff():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "submissions", "--export-jsonl", "out/owner-leads.jsonl",
    ])
    assert args.export_jsonl == "out/owner-leads.jsonl"


def test_service_prospects_parser_supports_jsonl_handoff():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "service-prospects", "--pipeline", "crypto_payments",
        "--export-jsonl", "out/payment-prospects.jsonl",
    ])
    assert args.pipeline == "crypto_payments"
    assert args.export_jsonl == "out/payment-prospects.jsonl"
