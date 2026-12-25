import json
import sqlite3
import pytest
from bd_master.database.repository import SQLiteRepository
from bd_master.models import AuditEvent, Company, Contact, Evidence, Opportunity, Pipeline
from bd_master.qualification.rules import qualify


def test_hft_cli_verification_hands_off_to_explicit_evidence_review(tmp_path, capsys, monkeypatch):
    from bd_master import __main__ as cli

    database = tmp_path / "hft-first-party-review.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company, actor="test")

    monkeypatch.setattr(
        cli, "inspect_first_party_page",
        lambda official, url, purpose: {
            "source_url": url,
            "page_title": "Example Markets | Liquidity",
            "text": "Example Markets provides market-making services to institutional clients. Our Binance spot trading symbol is ABCUSDT.",
            "retrieved_at": "2026-12-25T10:00:00+00:00",
            "purpose": purpose,
        },
    )
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "reviewer-verified")

    cli.main([
        "research", company.company_id, "--db", str(database), "hft-verify",
        "--url", "https://example.com/liquidity",
        "--purpose", "institutional",
    ])
    created = json.loads(capsys.readouterr().out)
    assessment_id = created["assessment_id"]
    assert created["verification"]["status"] == "SOURCE_AND_IDENTITY_VERIFIED"
    assert any(
        item["claim"] == "market_making_or_hft_activity"
        for item in created["verification"]["verified_claims"]
    )
    assert created["qualification_usable"] is False
    assert created["review_command"] is not None
    assert repo.list_pipeline_evidence(company.company_id, "market_making_hft") == []

    cli.main([
        "review-first-party-verification", company.company_id, str(assessment_id),
        "--decision", "APPROVE_AS_EVIDENCE",
        "--confirm-source-identity", "--confirm-claim-attribution",
        "--db", str(database),
    ])
    reviewed = json.loads(capsys.readouterr().out)
    assert reviewed["decision"] == "APPROVE_AS_EVIDENCE"
    evidence = repo.list_pipeline_evidence(company.company_id, "market_making_hft")
    assert any(item["claim"] == "market_making_or_hft_activity" for item in evidence)
    symbol_evidence = next(
        item for item in evidence
        if item["claim"] == "company_exchange_symbol_attribution"
    )
    assert "ABCUSDT" in symbol_evidence["excerpt"]
    assert repo.list_reviewed_commercial_metrics(company.company_id, "market_making_hft") == {}


def test_hft_verification_rejects_page_without_exact_company_identity(tmp_path, capsys, monkeypatch):
    from bd_master import __main__ as cli

    database = tmp_path / "hft-first-party-no-identity.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company, actor="test")
    monkeypatch.setattr(
        cli, "inspect_first_party_page",
        lambda official, url, purpose: {
            "source_url": url, "page_title": "Liquidity services",
            "text": "We provide market-making services.",
            "retrieved_at": "2026-12-25T10:00:00+00:00", "purpose": purpose,
        },
    )
    cli.main([
        "research", company.company_id, "--db", str(database), "hft-verify",
        "--url", "https://example.com/liquidity",
        "--purpose", "institutional",
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["verification"]["status"] == "IDENTITY_NOT_ESTABLISHED"
    assert result["review_command"] is None
    assert result["qualification_usable"] is False
    assert repo.list_pipeline_evidence(company.company_id, "market_making_hft") == []


def test_repository_persists_company_and_audit_trail(tmp_path):
    database = tmp_path / "bd-master.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Payments", "https://example.com")
    company.evidence.append(Evidence(
        "Official site", "https://example.com/payments",
        "crypto_payment_product_or_infrastructure",
        "Official product page describes crypto payment infrastructure",
        confidence=0.9,
    ))
    company.opportunities.append(Opportunity(Pipeline.CRYPTO_PAYMENTS, evidence=list(company.evidence)))
    qualify(company.opportunities[0])

    repo.save_company(company, actor="test")
    repo.save_company(company, actor="test")  # Repeated saves must not duplicate domain rows.
    companies = repo.list_companies()
    events = repo.list_audit_events(company.company_id)
    with sqlite3.connect(database) as connection:
        evidence_count = connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        opportunity_count = connection.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]

    assert len(companies) == 1
    assert companies[0]["name"] == "Example Payments"
    assert evidence_count == 1
    assert opportunity_count == 1
    assert len(events) == 2  # Both save operations remain auditable.
    assert events[0]["action"] == "company_saved"
    assert json.loads(events[0]["details_json"])["evidence_count"] == 1


def test_repository_records_explicit_audit_event(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit.sqlite3")
    repo.record_event(AuditEvent("company-1", "qualification_reviewed", "analyst", {"status": "REVIEW_REQUIRED"}))
    events = repo.list_audit_events("company-1")
    assert len(events) == 1
    assert events[0]["actor"] == "analyst"



def test_automated_decision_persists_and_submits_only_qualified_latest_snapshot(tmp_path, monkeypatch):
    from bd_master.qualification.decision import evaluate_candidate
    from bd_master.qualification.automated_analyst import ANALYST_PRINCIPAL, sign_automated_decision
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")

    repo = SQLiteRepository(tmp_path / "automated.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="test")
    source_a = {
        "source_name": "Official company site",
        "source_url": "https://example.com/about",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "The company is the registered entity and provides market-making services.",
        "source_reliability": 0.95,
        "claim": "company_identity_and_first_party_presence",
    }
    source_b = {
        "source_name": "Official company site",
        "source_url": "https://example.com/markets",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "The company actively provides professional market-making services.",
        "source_reliability": 0.95,
        "claim": "market_making_or_hft_activity",
    }
    source_b_independent = {
        "source_name": "Independent market research publisher",
        "source_url": "https://market-research.example/company-profile",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "Independent coverage identifies the company as an active market-making provider.",
        "source_reliability": 0.90,
        "claim": "market_making_or_hft_activity",
    }
    source_c = {
        "source_name": "Public registry",
        "source_url": "https://registry.example/entity",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "The entity is an active registered professional business.",
        "source_reliability": 0.95,
        "claim": "institutional_or_professional_presence",
    }
    source_d = {
        "source_name": "Public registry",
        "source_url": "https://registry.example/capacity",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "The company has documented commercial operating capacity.",
        "source_reliability": 0.95,
        "claim": "commercial_capacity",
    }
    source_e = {
        "source_name": "Official company site",
        "source_url": "https://example.com/buying",
        "observed_at": "2026-12-22T10:00:00+00:00",
        "excerpt": "The company is actively seeking market-making partners.",
        "source_reliability": 0.95,
        "claim": "buying_signals",
    }
    metrics = {
        "liquidity_and_trading_activity": {"value": 85, "source_url": source_b["source_url"], "observed_at": source_b["observed_at"], "method": "Documented internal 30-day scoring rubric"},
        "market_quality_need": {"value": 85, "source_url": source_b["source_url"], "observed_at": source_b["observed_at"], "method": "Documented internal 30-day scoring rubric"},
        "professional_maturity": {"value": 85, "source_url": source_c["source_url"], "observed_at": source_c["observed_at"], "method": "Documented internal 30-day scoring rubric"},
        "buying_signals": {"value": 85, "source_url": source_e["source_url"], "observed_at": source_e["observed_at"], "method": "Documented internal 30-day scoring rubric"},
        "ability_to_pay": {"value": 85, "source_url": source_d["source_url"], "observed_at": source_d["observed_at"], "method": "Documented internal 30-day scoring rubric"},
    }
    payload = {
        "pipeline": "market_making_hft",
        "company_website": "https://example.com",
        "identity_status": "VERIFIED",
        "hard_checks": {
            "token_or_entity_identity_verified": "PASS",
            "active_market_activity": "PASS",
            "professional_market_presence": "PASS",
            "commercial_capacity": "PASS",
        },
        "commercial_metrics": metrics,
        "evidence": [source_a, source_b, source_b_independent, source_c, source_d, source_e],
    }
    payload["evidence"].extend([
        {"source_name":"Exchange registry","source_url":"https://exchange-registry.example/account","observed_at":"2026-12-22T10:00:00+00:00","excerpt":"Registry links company to exchange account.","source_reliability":0.95,"claim":"company_exchange_account_control"},
        {"source_name":"Regulatory filing","source_url":"https://regulator.example/trading","observed_at":"2026-12-22T10:00:00+00:00","excerpt":"Filing documents company trading activity.","source_reliability":0.95,"claim":"verified_company_trading_activity"},
    ])
    decision = sign_automated_decision(evaluate_candidate(payload).to_dict())
    repo.save_automated_decision(company.company_id, decision, actor=ANALYST_PRINCIPAL)
    repo.add_contact(
        company.company_id,
        Contact(
            full_name="Alex Example", role="Head of Trading",
            source_url="https://example.com/team", email="alex@example.com",
        ),
        actor="analyst",
    )
    submissions = repo.list_submissions()
    assert len(submissions) == 1
    assert submissions[0]["company_id"] == company.company_id
    assert submissions[0]["status"] == "QUALIFIED_HIGH"
    assert submissions[0]["business_opportunities"]
    assert submissions[0]["business_opportunities"][0]["evidence_source"].startswith("https://")
    assert submissions[0]["service_recommendations"]
    assert "hft-liquidity-partnerships" in {
        item["service_id"] for item in submissions[0]["service_recommendations"]
    }
    assert all(item["evidence_sources"] for item in submissions[0]["service_recommendations"])
    assert submissions[0]["decision"]["metric_provenance"]["ability_to_pay"]["source_url"] == source_d["source_url"]
    assert submissions[0]["decision_maker_count"] == 1
    assert submissions[0]["contacts"][0]["full_name"] == "Alex Example"
    decision_maker = submissions[0]["service_recommendations"][0]["pitch_brief"]["decision_maker"]
    assert decision_maker["status"] == "SOURCE_ATTRIBUTED_PUBLIC_CONTACTS_AVAILABLE"
    assert decision_maker["contacts"][0]["full_name"] == "Alex Example"
    assert decision_maker["contacts"][0]["source_url"] == "https://example.com/team"

    payload["identity_status"] = "UNKNOWN"
    excluded = sign_automated_decision(evaluate_candidate(payload).to_dict())
    repo.save_automated_decision(company.company_id, excluded, actor=ANALYST_PRINCIPAL)
    assert repo.list_submissions() == []
    events = repo.list_audit_events(company.company_id)
    assert [event["action"] for event in events].count("automated_qualification_decision") == 2



def test_first_party_research_queue_returns_only_review_required_unresearched_pipelines(tmp_path):
    repo = SQLiteRepository(tmp_path / "research-queue.sqlite3")
    company = Company("New HFT Firm", "https://newhft.example")
    repo.save_company(company, actor="test")
    with sqlite3.connect(repo.database_path) as connection:
        connection.execute(
            "INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json) VALUES(?,?,?,?,?)",
            (company.company_id, Pipeline.MARKET_MAKING_HFT.value, "REVIEW_REQUIRED", 0, "[]"),
        )
        connection.commit()
        rows = repo.list_companies_requiring_first_party_research(
            [Pipeline.MARKET_MAKING_HFT.value]
        )
        assert len(rows) == 1
        assert rows[0]["company_id"] == company.company_id
        assert rows[0]["pipeline"] == Pipeline.MARKET_MAKING_HFT.value

        connection.execute("""
            INSERT INTO hft_activity_assessments(
                company_id,source_url,page_title,retrieved_at,assessment_json,
                review_status,qualification_usable,created_at
            ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)
        """, (
            company.company_id, "https://newhft.example/", "New HFT Firm",
            "2026-12-23T10:00:00+00:00", "{}", "2026-12-23T10:00:00+00:00",
        ))
        connection.commit()

    assert repo.list_companies_requiring_first_party_research(
        [Pipeline.MARKET_MAKING_HFT.value]
    ) == []


def test_first_party_research_queue_keeps_pipeline_opportunities_independent(tmp_path):
    repo = SQLiteRepository(tmp_path / "research-queue-pipelines.sqlite3")
    company = Company("Dual Pipeline Firm", "https://dual.example")
    repo.save_company(company, actor="test")
    with sqlite3.connect(repo.database_path) as connection:
        connection.execute(
            "INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json) VALUES(?,?,?,?,?)",
            (company.company_id, Pipeline.CRYPTO_PAYMENTS.value, "REVIEW_REQUIRED", 0, "[]"),
        )
        connection.execute(
            "INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json) VALUES(?,?,?,?,?)",
            (company.company_id, Pipeline.MARKET_MAKING_HFT.value, "REVIEW_REQUIRED", 0, "[]"),
        )
        connection.commit()

    rows = repo.list_companies_requiring_first_party_research()
    assert {(row["company_id"], row["pipeline"]) for row in rows} == {
        (company.company_id, Pipeline.MARKET_MAKING_HFT.value),
        (company.company_id, Pipeline.CRYPTO_PAYMENTS.value),
    }



def test_list_contacts_excludes_records_not_marked_public(tmp_path):
    database = tmp_path / "contacts.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Company", "https://example.com")
    repo.save_company(company, actor="test")

    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO contacts(
                   company_id,full_name,role,source_url,publicly_listed,email
               ) VALUES(?,?,?,?,?,?)""",
            [
                (company.company_id, "Public Person", "Director",
                 "https://example.com/team", 1, "public@example.com"),
                (company.company_id, "Private Person", "Employee",
                 "https://example.com/private", 0, "private@example.com"),
            ],
        )

    contacts = repo.list_contacts(company.company_id)

    assert [item["full_name"] for item in contacts] == ["Public Person"]
    assert all(item["publicly_listed"] == 1 for item in contacts)



def test_automated_decision_rejects_non_boolean_submission_eligibility(tmp_path):
    repo = SQLiteRepository(tmp_path / "strict-eligibility.sqlite3")
    company = Company("Example Company", "https://example.com")
    repo.save_company(company, actor="test")

    decision = {
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "submission_eligible": "false",
        "opportunity_score": 80,
        "evidence_confidence": 90,
        "evaluated_at": "2026-12-24T10:00:00+00:00",
        "reasons": [],
    }

    import pytest
    with pytest.raises(ValueError, match="submission_eligible must be a boolean"):
        repo.save_automated_decision(company.company_id, decision)



def test_qualification_evidence_and_reviewed_metrics_are_immutable(tmp_path):
    database = tmp_path / "qualification-records.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="test")

    with sqlite3.connect(database) as connection:
        evidence_cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company.company_id, "market_making_hft", "Official site",
             "https://example.com/markets", "market_making_or_hft_activity",
             "Official company disclosure", "2026-12-24T08:00:00+00:00", 0.95),
        )
        evidence_id = evidence_cursor.lastrowid
        metric_cursor = connection.execute(
            """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (company.company_id, "market_making_hft", "market_activity", 80.0,
             "https://example.com/markets", "2026-12-24T08:00:00+00:00",
             "analyst-reviewed source", "analyst", "2026-12-24T08:05:00+00:00",
             "2026-12-24T08:05:00+00:00"),
        )
        metric_id = metric_cursor.lastrowid

        with pytest.raises(sqlite3.IntegrityError, match="qualification evidence is immutable"):
            connection.execute(
                "UPDATE evidence SET confidence=0.01 WHERE evidence_id=?", (evidence_id,)
            )
        with pytest.raises(sqlite3.IntegrityError, match="qualification evidence is immutable"):
            connection.execute("DELETE FROM evidence WHERE evidence_id=?", (evidence_id,))

        with pytest.raises(sqlite3.IntegrityError, match="reviewed commercial metrics are immutable"):
            connection.execute(
                "UPDATE reviewed_commercial_metrics SET value=0 WHERE metric_id=?", (metric_id,)
            )
        with pytest.raises(sqlite3.IntegrityError, match="reviewed commercial metrics are immutable"):
            connection.execute(
                "DELETE FROM reviewed_commercial_metrics WHERE metric_id=?", (metric_id,)
            )



def test_audit_event_history_is_immutable(tmp_path):
    database = tmp_path / "append-only-audit.sqlite3"
    repo = SQLiteRepository(database)
    repo.record_event(AuditEvent(
        "company-1", "qualification_reviewed", "analyst", {"status": "REVIEW_REQUIRED"}
    ))

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="audit events are immutable"):
            connection.execute("UPDATE audit_events SET actor='forged' WHERE event_id=1")
        with pytest.raises(sqlite3.IntegrityError, match="audit events are immutable"):
            connection.execute("DELETE FROM audit_events WHERE event_id=1")

    assert len(repo.list_audit_events("company-1")) == 1



def test_repository_rejects_unsigned_or_forged_automated_decision(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "unsigned-decision.sqlite3")
    company = Company("Unsigned Example", "https://unsigned.example")
    repo.save_company(company, actor="test")
    decision = {
        "pipeline": "crypto_payments",
        "status": "EXCLUDE",
        "submission_eligible": False,
        "opportunity_score": 0.0,
        "evidence_confidence": 0.0,
        "evaluated_at": "2026-12-25T10:00:00+00:00",
        "reasons": ["No verified evidence"],
    }

    with pytest.raises(ValueError, match="authenticated automated analyst"):
        repo.save_automated_decision(company.company_id, decision, actor="automation")


def test_legacy_evidence_schema_migrates_with_new_hft_review_foreign_key(tmp_path):
    database = tmp_path / "legacy-evidence.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.executescript("""
            CREATE TABLE companies (
                company_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                website TEXT NOT NULL,
                country TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE evidence (
                evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id TEXT NOT NULL REFERENCES companies(company_id),
                source_name TEXT NOT NULL,
                source_url TEXT NOT NULL,
                claim TEXT NOT NULL,
                excerpt TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
                UNIQUE(company_id, source_url, claim, excerpt)
            );
            INSERT INTO companies(company_id,name,website,created_at)
            VALUES('legacy-company','Legacy Market Maker','https://legacy.example','2026-12-01T00:00:00+00:00');
            INSERT INTO evidence(company_id,source_name,source_url,claim,excerpt,observed_at,confidence)
            VALUES('legacy-company','Legacy source','https://legacy.example/about',
                   'company_identity_and_first_party_presence','Legacy identity excerpt',
                   '2026-12-01T00:00:00+00:00',0.8);
        """)

    repo = SQLiteRepository(database)
    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(evidence)")}
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        review_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hft_independent_evidence_reviews'"
        ).fetchone()
    assert "pipeline" in columns
    assert foreign_key_errors == []
    assert review_table is not None

    repo.add_evidence(
        "legacy-company", "market_making_hft",
        Evidence("Exchange registry", "https://registry.example/account",
                 "company_exchange_account_control", "Registry links company to account.",
                 confidence=0.95),
        actor="reviewer",
    )
    review_id = repo.review_hft_independent_evidence(
        "legacy-company", "market_making_hft", "company_exchange_account_control",
        "https://registry.example/account", "reviewer",
        company_attribution_confirmed=True, claim_attribution_confirmed=True,
        source_independence_confirmed=True,
        notes="Legacy migration retained valid evidence and review storage.",
    )
    assert review_id > 0


def test_legacy_hft_qualification_requires_separately_reviewed_external_sources(tmp_path):
    repo = SQLiteRepository(tmp_path / "legacy-hft-gate.sqlite3")
    company = Company("Legacy Gate Market Maker", "https://legacy-gate.example")
    repo.save_company(company, actor="reviewer")
    for claim, url in (
        ("market_making_or_hft_activity", "https://legacy-gate.example/markets"),
        ("institutional_or_professional_presence", "https://legacy-gate.example/team"),
        ("company_exchange_account_control", "https://registry.example/account"),
        ("verified_company_trading_activity", "https://regulator.example/trading"),
    ):
        repo.add_evidence(
            company.company_id, "market_making_hft",
            Evidence("Reviewed source", url, claim, f"Evidence for {claim}.", confidence=0.95),
            actor="reviewer",
        )

    blocked = repo.qualify_opportunity(company.company_id, "market_making_hft", "reviewer")
    assert blocked["status"] == "REVIEW_REQUIRED"
    assert any("distinct publishers" in reason for reason in blocked["reasons"])

    for claim, url in (
        ("company_exchange_account_control", "https://registry.example/account"),
        ("verified_company_trading_activity", "https://regulator.example/trading"),
    ):
        repo.review_hft_independent_evidence(
            company.company_id, "market_making_hft", claim, url, "reviewer",
            company_attribution_confirmed=True,
            claim_attribution_confirmed=True,
            source_independence_confirmed=True,
            notes="Reviewer confirms exact company, claim and independent source.",
        )

    approved = repo.qualify_opportunity(company.company_id, "market_making_hft", "reviewer")
    assert approved["status"] == "QUALIFIED"
