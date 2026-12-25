import json

from bd_master import __main__ as cli


def test_run_cycle_qualified_only_returns_only_qualified_leads(monkeypatch, capsys):
    qualified = [{
        "company_id": "company-1",
        "name": "Qualified Market Maker",
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "submission_eligible": True,
        "business_opportunities": [{
            "opportunity": "Market-making and liquidity partnership",
            "evidence_source": "https://maker.example/markets",
        }],
    }]

    class FakeRepository:
        def list_submissions(self, pipeline=None):
            assert pipeline is None
            return qualified

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "run_cycle", lambda *args, **kwargs: {
        "candidate_records": [{"company_id": "not-a-lead"}],
        "qualification_errors": ["internal detail"],
    })

    cli.main(["run-cycle", "--db", "test.sqlite3", "--qualified-only"])
    output_text = capsys.readouterr().out
    output = json.loads(output_text)

    assert output == qualified
    assert all(item["submission_eligible"] is True for item in output)
    assert "candidate_records" not in output_text


def test_submissions_command_returns_only_qualified_records(monkeypatch, capsys):
    class FakeRepository:
        def list_submissions(self, pipeline=None):
            return [{
                "company_id": "company-2",
                "status": "QUALIFIED_MEDIUM",
                "submission_eligible": True,
                "business_opportunities": [],
            }]

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    cli.main(["submissions", "--db", "test.sqlite3"])
    output = json.loads(capsys.readouterr().out)

    assert len(output) == 1
    assert output[0]["submission_eligible"] is True
