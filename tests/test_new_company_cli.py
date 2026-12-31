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



def test_registered_company_services_initializes_database_before_unified_research(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: calls.append(("init", args.db)))
    expected = {
        "record_type": "REGISTERED_COMPANY_UNIFIED_PROSPECT_REPORT",
        "company_count": 2,
        "activity_based_service_fit_candidate_count": 1,
        "service_provider_or_competitor_count": 1,
        "contact_research": {"channels_found": 3},
        "service_research": {"source_status_counts": {"OK": 1}, "pages_attempted": 2, "pages_fetched": 1},
    }
    monkeypatch.setattr(
        cli, "build_registered_company_prospect_report",
        lambda database, limit: calls.append(("research", database, limit)) or expected,
    )
    cli.main(["research-company-services", "--db", "fresh.sqlite3", "--limit", "12"])
    output = json.loads(capsys.readouterr().out)
    assert calls == [
        ("init", "fresh.sqlite3"),
        ("research", "fresh.sqlite3", 12),
    ]
    assert output["company_count"] == 2
    assert output["contact_channels_found"] == 3
    assert output["service_source_status_counts"] == {"OK": 1}
    assert output["service_pages_attempted"] == 2
    assert output["service_pages_fetched"] == 1
    assert output["qualification_effect"] == "NONE"
    assert output["outreach_sent"] is False



def test_discovered_domain_research_cli_initializes_db_and_keeps_identity_unapproved(monkeypatch, capsys):
    calls = []
    expected = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "company_count": 1,
        "identity_research": {"identity_candidates_loaded": 1, "company_records_created": 0},
        "activity_based_service_fit_candidate_count": 0,
        "contact_research": {"channels_found": 2},
        "service_research": {"source_status_counts": {"NO_MATCHING_PAGES": 1}, "pages_attempted": 0, "pages_fetched": 0},
    }
    monkeypatch.setattr(cli, "_repository", lambda args: calls.append(("init", args.db)))
    monkeypatch.setattr(
        cli, "build_discovered_domain_prospect_report",
        lambda database, limit, pipeline=None: calls.append(("research", database, limit, pipeline)) or expected,
    )
    cli.main(["research-discovered-company-domains", "--db", "leads.sqlite3", "--limit", "9"])
    result = json.loads(capsys.readouterr().out)
    assert calls == [("init", "leads.sqlite3"), ("research", "leads.sqlite3", 9, None)]
    assert result["identity_candidates_loaded"] == 1
    assert result["company_records_created"] == 0
    assert result["contact_channels_found"] == 2
    assert result["service_source_status_counts"] == {"NO_MATCHING_PAGES": 1}
    assert result["qualification_effect"] == "NONE"
    assert result["outreach_sent"] is False



def test_discovered_domain_cli_requires_explicit_persist_for_bulk_homepage_research(monkeypatch):
    import pytest
    monkeypatch.setattr(cli, "_repository", lambda args: object())
    with pytest.raises(SystemExit):
        cli.main(["research-discovered-company-domains", "--research-domains"])


def test_discovered_domain_cli_runs_bulk_homepage_research_when_persist_is_explicit(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: calls.append("init"))
    monkeypatch.setattr(
        cli, "research_unreviewed_domain_candidates",
        lambda database, limit, pipeline=None: calls.append(("research", database, limit, pipeline)) or {
            "candidate_count": 3, "researched_count": 2,
            "identity_candidates_found": 2, "fetch_failed_count": 1,
        },
    )
    expected = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "company_count": 1,
        "identity_research": {"identity_candidates_loaded": 1, "company_records_created": 0},
        "activity_based_service_fit_candidate_count": 1,
        "contact_research": {"channels_found": 1},
        "service_research": {"source_status_counts": {"OK": 1}, "pages_attempted": 1, "pages_fetched": 1},
    }
    monkeypatch.setattr(cli, "build_discovered_domain_prospect_report", lambda database, limit, pipeline=None: expected)
    cli.main([
        "research-discovered-company-domains", "--db", "leads.sqlite3",
        "--limit", "5", "--research-domains", "--persist",
    ])
    result = json.loads(capsys.readouterr().out)
    assert calls == ["init", ("research", "leads.sqlite3", 5, None)]
    assert result["domain_candidates_researched"] == 2
    assert result["domain_identity_candidates_found"] == 2
    assert result["domain_candidate_fetch_failures"] == 1
    assert result["company_records_created"] == 0



def test_discovered_domain_cli_can_run_free_search_through_contact_research(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_repository", lambda args: calls.append("init"))
    monkeypatch.setattr(
        cli, "discover_new_company_domains_from_web",
        lambda database, **kwargs: calls.append(("web", database, kwargs)) or {
            "candidate_count": 4, "new_candidates_persisted": 3,
        },
    )
    monkeypatch.setattr(
        cli, "research_unreviewed_domain_candidates",
        lambda database, limit, pipeline=None: calls.append(("homepage", database, limit, pipeline)) or {
            "researched_count": 3, "identity_candidates_found": 2,
        },
    )
    expected = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "company_count": 2,
        "identity_research": {"identity_candidates_loaded": 2, "company_records_created": 0},
        "activity_based_service_fit_candidate_count": 1,
        "contact_research": {"channels_found": 5},
        "service_research": {"source_status_counts": {"OK": 2}, "pages_attempted": 2, "pages_fetched": 2},
    }
    monkeypatch.setattr(cli, "build_discovered_domain_prospect_report", lambda database, limit, pipeline=None: expected)
    cli.main([
        "research-discovered-company-domains", "--db", "leads.sqlite3",
        "--limit", "50", "--max-queries", "4", "--search-results-per-query", "7",
        "--pipeline", "crypto_payments", "--web-search", "--persist",
    ])
    result = json.loads(capsys.readouterr().out)
    assert calls == [
        "init",
        ("web", "leads.sqlite3", {
            "pipeline": "crypto_payments", "persist": True,
            "max_queries": 4, "max_results_per_query": 7,
        }),
        ("homepage", "leads.sqlite3", 50, "crypto_payments"),
    ]
    assert result["web_search_candidates_discovered"] == 4
    assert result["web_search_candidates_persisted"] == 3
    assert result["domain_candidates_researched"] == 3
    assert result["domain_identity_candidates_found"] == 2
    assert result["company_records_created"] == 0
