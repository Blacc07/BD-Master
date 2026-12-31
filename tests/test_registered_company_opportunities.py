from bd_master.research import registered_company_opportunities as research


def test_registered_company_research_separates_provider_from_explicit_buyer(monkeypatch):
    def fake_fetch(website, **kwargs):
        assert kwargs["include_categories"] == ["market_activity", "payment_infrastructure"]
        return {
            "candidate_pages_attempted": 2,
            "pages": {
                "market_activity": [{ "status": "FETCHED_UNREVIEWED", "observation": {
                    "purpose": "market_activity", "source_url": website + "/liquidity",
                    "page_title": "Liquidity",
                    "text": "We provide market-making services and are seeking a liquidity partner for our token.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }}],
                "payment_infrastructure": [{ "status": "FETCHED_UNREVIEWED", "observation": {
                    "purpose": "payment_infrastructure", "source_url": website + "/payments",
                    "page_title": "Payments",
                    "text": "We operate a global marketplace with cross-border payments.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }}],
            },
        }
    monkeypatch.setattr(research, "fetch_discovered_research_pages", fake_fetch)
    report = research.research_registered_company_services([{
        "company_id": "co1", "name": "Example Co", "website": "https://example.org",
    }])
    company = report["companies"][0]
    assert company["market_making_provider_candidate"] is True
    assert company["explicit_liquidity_buyer_candidate"] is True
    assert company["buyer_context_candidate"] is True
    assert company["potential_buyer_candidate"] is True
    assert company["research_priority_band"] == "HIGH"
    assert company["research_priority_score"] == 80
    assert company["service_provider_or_competitor_candidate"] is True
    assert company["business_weaknesses"] == []
    assert company["missing_capability_inferred"] is False
    assert company["purchase_intent_confirmed"] is False
    assert company["qualification_usable"] is False
    assert report["qualification_effect"] == "NONE"


def test_market_activity_without_explicit_request_is_not_a_buyer(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1,
        "pages": {"market_activity": [{ "status": "FETCHED_UNREVIEWED", "observation": {
            "purpose": "market_activity", "source_url": "https://example.org/markets",
            "page_title": "Markets", "text": "We provide market-making services.",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
        }}]},
    })
    company = research.research_registered_company_services([{
        "name": "Example", "website": "https://example.org",
    }])["companies"][0]
    assert company["market_making_provider_candidate"] is True
    assert company["potential_buyer_candidate"] is False
    assert company["research_priority_score"] == 20


def test_company_without_activity_language_is_not_assigned_a_weakness(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1, "pages": {"market_activity": [{ "status": "FETCHED_UNREVIEWED", "observation": {
            "purpose": "market_activity", "source_url": "https://example.org/about",
            "page_title": "About", "text": "We build enterprise software.",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
        }}]},
    })
    company = research.research_registered_company_services([{
        "name": "Example", "website": "https://example.org",
    }])["companies"][0]
    assert company["hft_activity_findings"] == []
    assert company["business_weaknesses"] == []
    assert company["missing_capability_inferred"] is False


def test_registered_company_loader_reads_only_existing_companies(tmp_path):
    import sqlite3
    db = tmp_path / "companies.sqlite3"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT,name TEXT,website TEXT,created_at TEXT)")
    connection.execute("INSERT INTO companies VALUES(?,?,?,?)", ("c1","Example","https://example.org","2026-12-30"))
    connection.commit()
    connection.close()
    rows = research.load_registered_companies(str(db))
    assert rows == [{"company_id":"c1","name":"Example","website":"https://example.org"}]



def test_database_workflow_returns_unified_opportunities_and_public_contacts(tmp_path, monkeypatch):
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
        "pages": {"payment_infrastructure": [{"status": "FETCHED_UNREVIEWED", "observation": {
            "purpose": "payment_infrastructure",
            "source_url": website + "/payments",
            "page_title": "Payments",
            "text": "We are seeking a crypto payment integration provider for our marketplace.",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
        }}]},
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
    assert company["company_prospect_status"] == "EXPLICIT_SERVICE_BUYER_RESEARCH_CANDIDATE"
    assert company["contact_channel_count"] == 1
    assert report["contact_research"]["channels_found"] == 1
    assert report["purchase_intent_confirmed"] is False
    assert report["outreach_sent"] is False



def test_unified_report_distinguishes_company_research_only_and_surfaces_contact_errors(tmp_path, monkeypatch):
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
        "candidate_pages_attempted": 0, "pages": {},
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
    assert company["purchase_intent_confirmed"] is False
    assert report["contact_research"]["companies_with_contact_errors"] == 1
    assert report["contact_research"]["error_count"] == 1
    assert report["contact_research"]["pages_inspected"] == 1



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
    assert company["potential_buyer_candidate"] is False



def test_discovered_domain_identity_research_runs_without_company_promotion(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "discovered.sqlite3"
    connection = sqlite3.connect(db)
    connection.executescript("""
        CREATE TABLE new_company_candidates (
            candidate_id INTEGER PRIMARY KEY, candidate_domain TEXT, pipeline TEXT
        );
        CREATE TABLE new_company_identity_candidates (
            identity_candidate_id INTEGER PRIMARY KEY,
            candidate_id INTEGER, company_name TEXT, legal_name TEXT,
            organization_types_json TEXT, official_website TEXT, source_url TEXT,
            retrieved_at TEXT, source_type TEXT, review_status TEXT,
            qualification_usable INTEGER, created_at TEXT
        );
        CREATE TABLE new_company_identity_reviews (
            review_id INTEGER PRIMARY KEY, identity_candidate_id INTEGER UNIQUE,
            decision TEXT
        );
        INSERT INTO new_company_candidates VALUES (7,'exchange.example','market_making_hft');
        INSERT INTO new_company_candidates VALUES (8,'rejected.example','market_making_hft');
        INSERT INTO new_company_candidates VALUES (9,'payments.example','crypto_payments');
        INSERT INTO new_company_identity_candidates VALUES (
            11,7,'Exchange Example','Exchange Example Ltd','["organization"]',
            'https://exchange.example','https://exchange.example/','2026-12-30T10:00:00+00:00',
            'SCHEMA_ORG_ORGANIZATION_JSON_LD','UNREVIEWED',0,'2026-12-30T10:00:00+00:00'
        );
        INSERT INTO new_company_identity_candidates VALUES (
            12,8,'Rejected Identity','Rejected Ltd','[\"organization\"]',
            'https://rejected.example','https://rejected.example/','2026-12-30T10:00:00+00:00',
            'SCHEMA_ORG_ORGANIZATION_JSON_LD','UNREVIEWED',0,'2026-12-30T10:00:00+00:00'
        );
        INSERT INTO new_company_identity_candidates VALUES (
            13,9,'Payments Example','Payments Example Ltd','["organization"]',
            'https://payments.example','https://payments.example/','2026-12-30T10:00:00+00:00',
            'SCHEMA_ORG_ORGANIZATION_JSON_LD','UNREVIEWED',0,'2026-12-30T10:00:00+00:00'
        );
        INSERT INTO new_company_identity_reviews VALUES (1,12,'REJECT');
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
    assert company["company_prospect_status"] == "UNREVIEWED_COMPANY_IDENTITY_RESEARCH_ONLY"
    assert company["purchase_intent_confirmed"] is False
    assert company["qualification_usable"] is False
    assert report["outreach_sent"] is False
    payment_identities = research.load_unreviewed_company_identity_candidates(
        str(db), pipeline="crypto_payments",
    )
    assert [item["company_name"] for item in payment_identities] == ["Payments Example"]
    payment_report = research.build_discovered_domain_prospect_report(
        str(db), pipeline="crypto_payments",
    )
    assert payment_report["identity_research"]["identity_candidates_loaded"] == 1
    assert payment_report["companies"][0]["company_name"] == "Payments Example"
    assert payment_report["companies"][0]["source_pipeline"] == "crypto_payments"



def test_bulk_domain_research_only_fetches_unreviewed_nonqualifying_candidates(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "domain_candidates.sqlite3"
    connection = sqlite3.connect(db)
    connection.execute("""
        CREATE TABLE new_company_candidates(
            candidate_id INTEGER PRIMARY KEY, status TEXT, review_status TEXT,
            qualification_usable INTEGER, pipeline TEXT
        )
    """)
    connection.executemany("INSERT INTO new_company_candidates VALUES(?,?,?,?,?)", [
        (1, "DOMAIN_MENTION_CANDIDATE", "UNREVIEWED", 0, "market_making_hft"),
        (2, "DOMAIN_MENTION_CANDIDATE", "DISMISSED", 0, "market_making_hft"),
        (3, "DOMAIN_MENTION_CANDIDATE", "UNREVIEWED", 1, "market_making_hft"),
        (4, "FETCHED_UNREVIEWED", "UNREVIEWED", 0, "market_making_hft"),
        (5, "DOMAIN_MENTION_CANDIDATE", "UNREVIEWED", 0, "crypto_payments"),
    ])
    connection.commit()
    connection.close()
    calls = []
    monkeypatch.setattr(
        research, "research_new_company_domain_candidate",
        lambda database, candidate_id, **kwargs: calls.append((candidate_id, kwargs)) or {
            "candidate_id": candidate_id, "status": "FETCHED_UNREVIEWED",
            "identity_candidates_persisted": 1, "persisted": True,
        },
    )
    result = research.research_unreviewed_domain_candidates(
        str(db), limit=10, pipeline="market_making_hft",
    )
    assert [item[0] for item in calls] == [1]
    assert calls[0][1]["persist"] is True
    assert result["candidate_count"] == 1
    assert result["researched_count"] == 1
    assert result["identity_candidates_found"] == 1
    assert result["persisted"] is True
    assert result["qualification_effect"] == "NONE"
    payment_result = research.research_unreviewed_domain_candidates(
        str(db), limit=10, pipeline="crypto_payments",
    )
    assert [item[0] for item in calls] == [1, 5]
    assert payment_result["candidate_count"] == 1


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
        "purchase_intent_confirmed": False,
        "outreach_sent": False,
    }
