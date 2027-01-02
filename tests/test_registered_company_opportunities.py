from bd_master.research import registered_company_opportunities as research


def _page(url, purpose, text, retrieved_at="2026-12-31T09:00:00+00:00"):
    return {
        "status": "FETCHED_UNREVIEWED",
        "observation": {
            "purpose": purpose,
            "source_url": url,
            "page_title": "Company activity",
            "text": text,
            "retrieved_at": retrieved_at,
        },
    }


def test_registered_company_research_preserves_market_quality_context_without_scoring(monkeypatch):
    def fake_fetch(website, **kwargs):
        assert kwargs["include_categories"] == ["market_activity", "payment_infrastructure", "decision_makers"]
        return {
            "candidate_pages_attempted": 1,
            "candidate_pages_fetched": 1,
            "pages": {
                "market_activity": [_page(
                    website + "/markets", "market_activity",
                    "Our token markets currently have thin liquidity and wide bid-ask spreads.",
                )],
            },
        }
    monkeypatch.setattr(research, "fetch_discovered_research_pages", fake_fetch)
    report = research.research_registered_company_services([{
        "company_id": "co1", "name": "Example Co", "website": "https://example.org",
    }])
    company = report["companies"][0]
    assert company["market_quality_concern_observed"] is True
    assert company["activity_based_service_fit_candidate"] is True
    assert "FIRST_PARTY_MARKET_QUALITY_CONCERN" in company["research_context"]
    assert "research_priority_band" not in company
    assert "research_priority_score" not in company
    assert company["business_weaknesses"]
    assert company["missing_capability_inferred"] is False
    assert company["qualification_usable"] is False
    assert report["activity_based_service_fit_candidate_count"] == 1


def test_payment_platform_activity_is_review_candidate_not_proof_of_missing_capability(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 1,
        "pages": {
            "payment_infrastructure": [_page(
                website + "/payments", "payment_infrastructure",
                "We operate a merchant payment gateway and checkout platform for B2B merchants.",
            )],
        },
    })
    company = research.research_registered_company_services([{
        "name": "Payment Platform", "website": "https://payments.example",
    }])["companies"][0]
    assert company["payment_platform_activity_observed"] is True
    assert company["crypto_payment_support_not_observed_in_reviewed_pages"] is True
    assert company["activity_based_service_fit_candidate"] is True
    assert company["missing_capability_inferred"] is False
    assert company["business_weaknesses"] == []


def test_existing_crypto_payment_provider_is_separate_from_integration_fit(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 1,
        "pages": {
            "payment_infrastructure": [_page(
                website + "/payments", "payment_infrastructure",
                "We operate a crypto payment gateway and process stablecoin payments for merchants.",
            )],
        },
    })
    company = research.research_registered_company_services([{
        "name": "Crypto Provider", "website": "https://provider.example",
    }])["companies"][0]
    assert company["crypto_payment_support_observed"] is True
    assert company["crypto_payment_support_not_observed_in_reviewed_pages"] is False
    assert company["integration_fit_review_candidates"] == []
    assert company["service_provider_or_competitor_candidate"] is True


def test_company_without_activity_language_is_not_assigned_a_weakness(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 1,
        "pages": {"market_activity": [_page(
            "https://example.org/about", "market_activity",
            "We build enterprise software.",
        )]},
    })
    company = research.research_registered_company_services([{
        "name": "Example", "website": "https://example.org",
    }])["companies"][0]
    assert company["hft_activity_findings"] == []
    assert company["business_weaknesses"] == []
    assert company["activity_based_service_fit_candidate"] is False
    assert company["missing_capability_inferred"] is False


def test_registered_company_loader_reads_only_existing_companies(tmp_path):
    import sqlite3
    db = tmp_path / "companies.sqlite3"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT,name TEXT,website TEXT,created_at TEXT)")
    connection.execute("INSERT INTO companies VALUES(?,?,?,?)", (
        "c1", "Example", "https://example.org", "2026-12-30",
    ))
    connection.commit()
    connection.close()
    rows = research.load_registered_companies(str(db))
    assert rows == [{"company_id": "c1", "name": "Example", "website": "https://example.org"}]


def test_database_workflow_returns_activity_based_opportunities_and_public_contacts(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "companies.sqlite3"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT,name TEXT,website TEXT,created_at TEXT)")
    connection.execute("INSERT INTO companies VALUES(?,?,?,?)", (
        "c1", "Payment Platform", "https://payments.example", "2026-12-30",
    ))
    connection.commit()
    connection.close()
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 1,
        "pages": {"payment_infrastructure": [_page(
            website + "/payments", "payment_infrastructure",
            "We operate a merchant payment gateway and checkout platform for B2B merchants.",
        )]},
    })
    monkeypatch.setattr(research, "discover_company_contact_channels", lambda **kwargs: {
        "company_name": kwargs["company_name"],
        "official_website": kwargs["official_website"],
        "candidate_count": 1,
        "candidates": [{
            "channel_type": "OFFICIAL_WORK_EMAIL",
            "channel_value": "partnerships@payments.example",
            "verification_status": "PUBLISHED_BY_COMPANY",
        }],
        "outreach_sent": False,
    })
    report = research.build_registered_company_prospect_report(str(db))
    assert report["record_type"] == "REGISTERED_COMPANY_UNIFIED_PROSPECT_REPORT"
    assert report["company_count"] == 1
    company = report["companies"][0]
    assert company["company_prospect_status"] == "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE"
    assert company["contact_channel_count"] == 1
    assert report["contact_research"]["channels_found"] == 1
    assert report["outreach_sent"] is False


def test_unified_report_distinguishes_research_only_and_surfaces_contact_errors(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "companies.sqlite3"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT,name TEXT,website TEXT,created_at TEXT)")
    connection.execute("INSERT INTO companies VALUES(?,?,?,?)", (
        "c2", "Quiet Exchange", "https://quiet.example", "2026-12-30",
    ))
    connection.commit()
    connection.close()
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 0, "candidate_pages_fetched": 0, "pages": {},
    })
    monkeypatch.setattr(research, "discover_company_contact_channels", lambda **kwargs: {
        "company_name": kwargs["company_name"],
        "official_website": kwargs["official_website"],
        "candidate_count": 0, "candidates": [],
        "pages_inspected": 1,
        "errors": [{"url": kwargs["official_website"], "error": "TimeoutError"}],
        "outreach_sent": False,
    })
    report = research.build_registered_company_prospect_report(str(db))
    company = report["companies"][0]
    assert company["company_prospect_status"] == "COMPANY_SERVICE_RESEARCH_ONLY"
    assert report["contact_research"]["companies_with_contact_errors"] == 1
    assert report["contact_research"]["error_count"] == 1


def test_failed_first_party_page_fetch_is_not_reported_as_success(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 0,
        "pages": {"market_activity": [{
            "url": website + "/markets",
            "status": "FETCH_FAILED",
            "observation": None,
            "error": "timeout",
        }]},
    })
    report = research.research_registered_company_services([{
        "company_id": "c3", "name": "Unavailable Exchange",
        "website": "https://unavailable.example",
    }])
    company = report["companies"][0]
    assert company["source_status"] == "UNAVAILABLE"
    assert company["pages_attempted"] == 1
    assert company["pages_fetched"] == 0
    assert company["pages_assessed"] == 0
    assert company["errors"][0]["error_type"] == "FIRST_PARTY_PAGE_FETCH_FAILED"


def test_discovered_domain_identity_research_runs_without_company_promotion(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "discovered.sqlite3"
    connection = sqlite3.connect(db)
    connection.executescript("""
        CREATE TABLE new_company_candidates (
            candidate_id INTEGER PRIMARY KEY, candidate_domain TEXT, pipeline TEXT,
            status TEXT, review_status TEXT, qualification_usable INTEGER
        );
        CREATE TABLE new_company_identity_candidates (
            identity_candidate_id INTEGER PRIMARY KEY, candidate_id INTEGER,
            company_name TEXT, legal_name TEXT, organization_types_json TEXT,
            official_website TEXT, source_url TEXT, retrieved_at TEXT, source_type TEXT,
            review_status TEXT, qualification_usable INTEGER, created_at TEXT
        );
        CREATE TABLE new_company_identity_reviews (
            review_id INTEGER PRIMARY KEY, identity_candidate_id INTEGER UNIQUE, decision TEXT
        );
        INSERT INTO new_company_candidates VALUES
          (7,'exchange.example','market_making_hft','DOMAIN_MENTION_CANDIDATE','UNREVIEWED',0);
        INSERT INTO new_company_identity_candidates VALUES (
          11,7,'Exchange Example','Exchange Example Ltd','["organization"]',
          'https://exchange.example','https://exchange.example/','2026-12-30T10:00:00+00:00',
          'SCHEMA_ORG_ORGANIZATION_JSON_LD','UNREVIEWED',0,'2026-12-30T10:00:00+00:00'
        );
    """)
    connection.commit()
    connection.close()
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 0, "candidate_pages_fetched": 0, "pages": {},
    })
    monkeypatch.setattr(research, "discover_company_contact_channels", lambda **kwargs: {
        "company_name": kwargs["company_name"], "official_website": kwargs["official_website"],
        "candidate_count": 0, "candidates": [], "pages_inspected": 0, "errors": [],
        "outreach_sent": False,
    })
    report = research.build_discovered_domain_prospect_report(str(db), pipeline="market_making_hft")
    assert report["record_type"] == "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH"
    assert report["identity_research"]["identity_candidates_loaded"] == 1
    assert report["identity_research"]["company_records_created"] == 0
    company = report["companies"][0]
    assert company["company_name"] == "Exchange Example"
    assert company["company_identity_status"] == "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE"
    assert company["identity_candidate_id"] == 11
    assert company["source_pipeline"] == "market_making_hft"


def test_bulk_domain_research_empty_database_returns_complete_summary(tmp_path):
    db = tmp_path / "empty.sqlite3"
    result = research.research_unreviewed_domain_candidates(str(db), limit=5)
    assert result == {
        "candidate_count": 0,
        "researched_count": 0,
        "identity_candidates_found": 0,
        "fetch_failed_count": 0,
        "results": [],
        "persisted": True,
        "qualification_effect": "NONE",
        "outreach_sent": False,
    }

def test_market_making_activity_is_not_mislabeled_as_hft_or_a_customer_gap(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda website, **kwargs: {
        "candidate_pages_attempted": 1,
        "candidate_pages_fetched": 1,
        "pages": {"market_activity": [_page(
            website + "/markets", "market_activity",
            "We operate professional market-making and liquidity provision services.",
        )]},
    })
    company = research.research_registered_company_services([{
        "name": "Market Maker", "website": "https://maker.example",
    }])["companies"][0]
    assert company["hft_activity_findings"] == []
    assert company["market_making_activity_observed"] is True
    assert company["hft_activity_observed"] is False
    assert company["activity_based_service_fit_candidate"] is False
    assert company["service_provider_or_competitor_candidate"] is True
    assert "research_priority_band" not in company
    assert "research_priority_score" not in company



def test_registered_company_research_extracts_unreviewed_decision_maker_proof(monkeypatch):
    website = "https://example.org"
    page = {
        "source_url": website + "/team",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
        "page_title": "Team",
        "text": "Jane Example — Head of Markets. Contact our partnerships team.",
        "structured_data": [],
    }

    def fake_fetch(*args, **kwargs):
        return {
            "candidate_pages_attempted": 1,
            "candidate_pages_fetched": 1,
            "pages": {"decision_makers": [_page(website + "/team", "decision_makers", page["text"], retrieved_at=page["retrieved_at"])]},
            "errors": [],
        }

    monkeypatch.setattr(research, "fetch_discovered_research_pages", fake_fetch)
    result = research.research_registered_company_services([{
        "name": "Example Protocol", "website": website,
    }])["companies"][0]
    assert result["decision_maker_required"] is True
    assert result["decision_maker_found"] is False
    assert result["decision_maker_candidate_count"] >= 1
    person = result["decision_maker_candidates"][0]
    assert person["full_name"] == "Jane Example"
    assert person["observed_title"] == "Head of Markets"
    assert person["role_status"] == "UNKNOWN"
    assert "last_verified_at" not in person
    assert person["first_observed_at"] == "2027-01-02T10:00:00+00:00"
    assert person["source_url"] == website + "/team"
    assert "Jane Example" in person["source_excerpt"]


def test_domain_research_queue_does_not_starve_older_unresearched_candidates(monkeypatch, tmp_path):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    from bd_master.database.repository import SQLiteRepository

    db = tmp_path / "domain-queue.sqlite3"
    SQLiteRepository(db)
    now = datetime.now(timezone.utc)
    connection = sqlite3.connect(db)
    connection.executescript("""
        CREATE TABLE new_company_candidates (
            candidate_id INTEGER PRIMARY KEY, signal_id TEXT, pipeline TEXT,
            status TEXT, review_status TEXT, qualification_usable INTEGER
        );
        CREATE TABLE new_company_domain_observations (
            observation_id INTEGER PRIMARY KEY, candidate_id INTEGER, retrieved_at TEXT
        );
    """)
    for candidate_id in range(1, 26):
        connection.execute(
            "INSERT INTO new_company_candidates VALUES(?,?,?,?,?,?)",
            (candidate_id, f"signal-{candidate_id}", "market_making_hft",
             "DOMAIN_MENTION_CANDIDATE", "UNREVIEWED", 0),
        )
    recent = (now - timedelta(days=1)).isoformat()
    for candidate_id in range(6, 26):
        connection.execute(
            "INSERT INTO new_company_domain_observations(candidate_id,retrieved_at) VALUES(?,?)",
            (candidate_id, recent),
        )
    connection.commit()
    connection.close()

    selected = []
    monkeypatch.setattr(
        research, "research_new_company_domain_candidate",
        lambda _db, candidate_id, **kwargs: (
            selected.append(candidate_id) or {
                "candidate_id": candidate_id, "status": "FETCHED_UNREVIEWED",
                "identity_candidates_persisted": 0,
            }
        ),
    )
    result = research.research_unreviewed_domain_candidates(
        str(db), limit=20, refresh_after_days=7,
    )
    assert selected == [1, 2, 3, 4, 5]
    assert result["candidate_count"] == 5
    assert result["researched_count"] == 5
