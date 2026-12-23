import json
import sqlite3
from bd_master.database.repository import SQLiteRepository
from bd_master.models import AuditEvent, Company, Evidence, Opportunity, Pipeline
from bd_master.qualification.rules import qualify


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
