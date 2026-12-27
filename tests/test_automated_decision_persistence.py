import json
import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.qualification.automated_analyst import (
    ANALYST_PRINCIPAL,
    sign_automated_decision,
)


KEY = "automated-decision-persistence-test-secret-at-least-32-bytes"


def _decision(**overrides):
    value = {
        "pipeline": "crypto_payments",
        "status": "QUALIFIED_MEDIUM",
        "submission_eligible": True,
        "opportunity_score": 68.5,
        "evidence_confidence": 91.0,
        "reasons": ["Fresh reviewed evidence and commercial thresholds passed"],
        "evaluated_at": "2026-12-27T10:00:00+00:00",
    }
    value.update(overrides)
    return sign_automated_decision(value, secret=KEY)


def test_signed_automated_decision_updates_opportunity_projection_and_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", KEY)
    repository = SQLiteRepository(tmp_path / "automated-decision.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repository.save_company(company)

    decision_id = repository.save_automated_decision(
        company.company_id, _decision(), actor=ANALYST_PRINCIPAL,
    )

    with sqlite3.connect(repository.database_path) as connection:
        opportunity = connection.execute(
            """SELECT status,score,reasons_json FROM opportunities
               WHERE company_id=? AND pipeline='crypto_payments'""",
            (company.company_id,),
        ).fetchone()
        audit = connection.execute(
            """SELECT action,actor,details_json FROM audit_events
               WHERE entity_id=? ORDER BY rowid DESC LIMIT 1""",
            (company.company_id,),
        ).fetchone()
        stored = connection.execute(
            """SELECT status,submission_eligible,opportunity_score
               FROM qualification_decisions WHERE decision_id=?""",
            (decision_id,),
        ).fetchone()

    assert opportunity[0] == "QUALIFIED"
    assert opportunity[1] == 68.5
    assert json.loads(opportunity[2]) == ["Fresh reviewed evidence and commercial thresholds passed"]
    assert audit[0] == "automated_qualification_decision"
    assert audit[1] == ANALYST_PRINCIPAL
    assert json.loads(audit[2])["decision_id"] == decision_id
    assert stored == ("QUALIFIED_MEDIUM", 1, 68.5)


def test_signed_noneligible_decision_maps_to_nonqualified_opportunity_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", KEY)
    repository = SQLiteRepository(tmp_path / "automated-decision-monitor.sqlite3")
    company = Company("Monitoring Example", "https://monitor.example")
    repository.save_company(company)

    repository.save_automated_decision(
        company.company_id,
        _decision(
            status="MONITOR", submission_eligible=False,
            opportunity_score=42.0, reasons=["Buying intent remains unconfirmed"],
        ),
        actor=ANALYST_PRINCIPAL,
    )

    with sqlite3.connect(repository.database_path) as connection:
        row = connection.execute(
            """SELECT status,score,reasons_json FROM opportunities
               WHERE company_id=? AND pipeline='crypto_payments'""",
            (company.company_id,),
        ).fetchone()
    assert row[0] == "MONITOR"
    assert row[1] == 42.0
    assert json.loads(row[2]) == ["Buying intent remains unconfirmed"]


def test_automated_decision_persistence_is_idempotent_for_same_decision_content(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", KEY)
    repository = SQLiteRepository(tmp_path / "automated-decision-idempotency.sqlite3")
    company = Company("Idempotent Example", "https://idempotent.example")
    repository.save_company(company)
    decision = _decision()

    first = repository.save_automated_decision(
        company.company_id, decision, actor=ANALYST_PRINCIPAL,
    )
    repeated = repository.save_automated_decision(
        company.company_id, decision, actor=ANALYST_PRINCIPAL,
    )

    assert repeated == first
    with sqlite3.connect(repository.database_path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM qualification_decisions WHERE company_id=?",
            (company.company_id,),
        ).fetchone()[0]
        audit_count = connection.execute(
            """SELECT COUNT(*) FROM audit_events
               WHERE entity_id=? AND action='automated_qualification_decision'""",
            (company.company_id,),
        ).fetchone()[0]
    assert count == 1
    assert audit_count == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "QUALIFIED_HIGH", "submission_eligible": False},
        {"status": "MONITOR", "submission_eligible": True},
    ],
)
def test_automated_decision_rejects_inconsistent_eligibility(tmp_path, monkeypatch, overrides):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", KEY)
    repository = SQLiteRepository(tmp_path / "automated-decision-invalid.sqlite3")
    company = Company("Invalid Decision Example", "https://invalid.example")
    repository.save_company(company)

    with pytest.raises(ValueError, match="Only qualified high/medium"):
        repository.save_automated_decision(
            company.company_id, _decision(**overrides), actor=ANALYST_PRINCIPAL,
        )

def test_newer_noneligible_decision_revokes_older_submission(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", KEY)
    repository = SQLiteRepository(tmp_path / "automated-decision-revocation.sqlite3")
    company = Company("Decision Revocation Example", "https://revocation.example")
    repository.save_company(company)

    qualified = _decision()
    repository.save_automated_decision(
        company.company_id, qualified, actor=ANALYST_PRINCIPAL,
    )
    assert len(repository.list_submissions("crypto_payments")) == 1

    monitor = _decision(
        status="MONITOR",
        submission_eligible=False,
        opportunity_score=42.0,
        reasons=["Buying intent is no longer sufficiently supported"],
        evaluated_at="2026-12-27T11:00:00+00:00",
    )
    repository.save_automated_decision(
        company.company_id, monitor, actor=ANALYST_PRINCIPAL,
    )

    # The most recent decision governs eligibility; an older qualified
    # snapshot must never remain exportable after a newer monitor decision.
    assert repository.list_submissions("crypto_payments") == []
