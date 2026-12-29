from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "evidence-create.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("evidence-maker", "evidence-checker"):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (ISSUER, subject, TENANT, now, now),
            )
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, subject, "evidence:review", now, "bootstrap"),
            )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example HFT", "https://example.com", now),
        )
    return repo


def test_evidence_creation_requires_persisted_maker_checker_and_is_atomic(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    created = create_review_action_request(
        repo, principal("evidence-maker"), operation="evidence.create",
        payload={
            "company_id": "company-1", "pipeline": "market_making_hft",
            "source_name": "Official company page",
            "source_url": "https://example.com/market-making",
            "claim": "market_making_or_hft_activity",
            "excerpt": "The company operates an institutional market-making desk.",
            "observed_at": observed, "confidence": 0.8,
        },
        notes="Maker submits source-backed HFT activity evidence for independent review.",
        idempotency_key="evidence-maker-request-001",
    )
    request_id = created["response"]["request_id"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
    result = decide_review_action_request(
        repo, principal("evidence-checker"), request_id=request_id,
        decision="APPROVE", idempotency_key="evidence-checker-decision-001",
    )
    assert result["response"]["inserted"] is True
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        evidence = connection.execute("SELECT * FROM evidence").fetchone()
        opportunity = connection.execute("SELECT status FROM opportunities").fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "evidence-checker"
        assert evidence["claim"] == "market_making_or_hft_activity"
        assert evidence["pipeline"] == "market_making_hft"
        assert opportunity["status"] == "REVIEW_REQUIRED"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_evidence_request_rejects_cross_pipeline_claim_before_persistence(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    with pytest.raises(ValueError, match="not recognized"):
        create_review_action_request(
            repo, principal("evidence-maker"), operation="evidence.create",
            payload={
                "company_id": "company-1", "pipeline": "crypto_payments",
                "source_name": "Official company page",
                "source_url": "https://example.com/payments",
                "claim": "market_making_or_hft_activity",
                "excerpt": "This is an unrelated HFT claim.",
                "observed_at": observed, "confidence": 0.8,
            },
            idempotency_key="evidence-invalid-request-001",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM review_action_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0


def test_evidence_creation_rejects_self_approval(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    created = create_review_action_request(
        repo, principal("evidence-maker"), operation="evidence.create",
        payload={
            "company_id": "company-1", "pipeline": "market_making_hft",
            "source_name": "Official company page",
            "source_url": "https://example.com/market-making",
            "claim": "market_making_or_hft_activity",
            "excerpt": "The company operates an institutional market-making desk.",
            "observed_at": observed, "confidence": 0.8,
        },
        idempotency_key="evidence-self-approval-request",
    )
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        decide_review_action_request(
            repo, principal("evidence-maker"),
            request_id=created["response"]["request_id"], decision="APPROVE",
            idempotency_key="evidence-self-approval-decision",
        )


def test_generic_evidence_request_cannot_assert_verified_payment_activity(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    with pytest.raises(ValueError, match="not recognized"):
        create_review_action_request(
            repo, principal("evidence-maker"), operation="evidence.create",
            payload={
                "company_id": "company-1", "pipeline": "crypto_payments",
                "source_name": "Company payment page",
                "source_url": "https://example.com/payments",
                "claim": "verified_payment_activity",
                "excerpt": "This would incorrectly claim payment activity.",
                "observed_at": observed, "confidence": 0.9,
            },
            idempotency_key="evidence-payment-activity-001",
        )



def test_evidence_maker_request_rejects_signed_source_url_before_persistence(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    with pytest.raises(ValueError, match="credential or signed-URL"):
        create_review_action_request(
            repo, principal("evidence-maker"), operation="evidence.create",
            payload={
                "company_id": "company-1", "pipeline": "market_making_hft",
                "source_name": "Independent source",
                "source_url": "https://publisher.example/report?token=private-value",
                "claim": "market_making_or_hft_activity",
                "excerpt": "Independent evidence of HFT activity.",
                "observed_at": observed, "confidence": 0.8,
            },
            notes="Maker submits source-backed evidence for independent review.",
            idempotency_key="evidence-signed-url-request-001",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM review_action_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
