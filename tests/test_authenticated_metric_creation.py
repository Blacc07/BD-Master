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


def seeded_repository(tmp_path, *, with_evidence=True):
    repo = SQLiteRepository(tmp_path / "metric-create.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("metric-maker", "metric-checker"):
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
                (ISSUER, subject, "metrics:review", now, "bootstrap"),
            )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example HFT", "https://example.com", now),
        )
        if with_evidence:
            connection.execute(
                """INSERT INTO evidence(
                       company_id,pipeline,source_name,source_url,claim,excerpt,
                       observed_at,confidence
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                ("company-1", "market_making_hft", "Official source",
                 "https://example.com/market-making", "market_making_or_hft_activity",
                 "The company operates an institutional market-making desk.", now, 0.8),
            )
    return repo


def make_request(repo, *, source_url="https://example.com/market-making"):
    observed = datetime.now(timezone.utc).isoformat()
    return create_review_action_request(
        repo, principal("metric-maker"), operation="reviewed_metric.create",
        payload={
            "company_id": "company-1", "pipeline": "market_making_hft",
            "metric_name": "liquidity_and_trading_activity", "value": 82.5,
            "source_url": source_url,
            "observed_at": observed,
            "method": "Reviewer-calculated activity index from the cited evidence.",
        },
        notes="Maker submits an evidence-backed commercial metric for independent review.",
        idempotency_key="metric-maker-request-0001",
    )


def test_reviewed_metric_requires_evidence_and_persisted_maker_checker(tmp_path):
    repo = seeded_repository(tmp_path)
    created = make_request(repo)
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal("metric-checker"), request_id=request_id,
        decision="APPROVE", idempotency_key="metric-checker-decision-0001",
    )
    assert result["response"]["metric_name"] == "liquidity_and_trading_activity"
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        metric = connection.execute("SELECT * FROM reviewed_commercial_metrics").fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "metric-checker"
        assert metric["reviewed_by"] == "metric-checker"
        assert metric["value"] == 82.5
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_reviewed_metric_cannot_be_created_without_required_evidence(tmp_path):
    repo = seeded_repository(tmp_path, with_evidence=False)
    request_id = make_request(repo)["response"]["request_id"]
    with pytest.raises(ValueError, match="lacks the required"):
        decide_review_action_request(
            repo, principal("metric-checker"), request_id=request_id,
            decision="APPROVE", idempotency_key="metric-checker-no-evidence-0001",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 0
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?", (request_id,)
        ).fetchone()[0] == "PENDING"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_metric_request_rejects_self_approval(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = make_request(repo)["response"]["request_id"]
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        decide_review_action_request(
            repo, principal("metric-maker"), request_id=request_id,
            decision="APPROVE", idempotency_key="metric-self-approval-0001",
        )


def test_generic_metric_request_cannot_create_payment_activity_metric(tmp_path):
    repo = seeded_repository(tmp_path)
    observed = datetime.now(timezone.utc).isoformat()
    with pytest.raises(ValueError, match="external corroboration"):
        create_review_action_request(
            repo, principal("metric-maker"), operation="reviewed_metric.create",
            payload={
                "company_id": "company-1", "pipeline": "crypto_payments",
                "metric_name": "payment_activity", "value": 90,
                "source_url": "https://example.com/payments",
                "observed_at": observed,
                "method": "Manual reviewer calculation from the source.",
            },
            idempotency_key="metric-payment-activity-001",
        )



def test_metric_maker_request_rejects_signed_source_url_before_persistence(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="credential or signed-URL"):
        make_request(repo, source_url="https://publisher.example/report?X-Goog-Signature=private-value")
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM review_action_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
