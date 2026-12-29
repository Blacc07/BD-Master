import json

from bd_master import __main__ as cli


def test_new_company_domain_scan_defaults_to_dry_run(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: object())

    def scan(database, **kwargs):
        calls.append((database, kwargs))
        return {"run_mode": "DRY_RUN", "candidate_count": 2, "newly_persisted": 0}

    monkeypatch.setattr(cli, "scan_new_company_domains", scan)
    cli.main(["new-company-domains", "scan", "--db", "test.sqlite3",
              "--pipeline", "crypto_payments"])

    result = json.loads(capsys.readouterr().out)
    assert calls == [("test.sqlite3", {
        "pipeline": "crypto_payments", "persist": False,
        "actor": "research_automation",
    })]
    assert result["run_mode"] == "DRY_RUN"
    assert result["newly_persisted"] == 0


def test_new_company_domain_scan_persistence_requires_explicit_flag(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: object())
    monkeypatch.setattr(
        cli, "scan_new_company_domains",
        lambda database, **kwargs: calls.append(kwargs) or {"run_mode": "PERSIST"},
    )

    cli.main(["new-company-domains", "scan", "--persist", "--actor", "operator"])
    assert calls == [{
        "pipeline": None, "persist": True, "actor": "research_automation",
    }]
    assert json.loads(capsys.readouterr().out)["run_mode"] == "PERSIST"


def test_new_company_homepage_research_is_dry_run_by_default(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: object())
    monkeypatch.setattr(
        cli, "research_new_company_domain",
        lambda database, candidate_id, **kwargs:
            calls.append((database, candidate_id, kwargs))
            or {"status": "FETCHED_UNREVIEWED", "persisted": False},
    )

    cli.main(["research-new-company-domain", "7", "--db", "test.sqlite3"])
    result = json.loads(capsys.readouterr().out)
    assert calls == [("test.sqlite3", 7, {
        "persist": False, "actor": "research_automation",
    })]
    assert result["persisted"] is False


def test_new_company_homepage_research_persist_is_explicit(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: object())
    monkeypatch.setattr(
        cli, "research_new_company_domain",
        lambda database, candidate_id, **kwargs:
            calls.append(kwargs) or {"persisted": True},
    )

    cli.main(["research-new-company-domain", "7", "--persist"])
    assert calls == [{"persist": True, "actor": "research_automation"}]
    assert json.loads(capsys.readouterr().out)["persisted"] is True
