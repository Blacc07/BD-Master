from datetime import datetime, timezone
import json

from bd_master.auth.entra import ReviewerPrincipal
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
    repo = SQLiteRepository(tmp_path / "payment-claim-review.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    claim = {
        "excerpt": "The official company page describes its stablecoin payment infrastructure.",
        "reporting_period_status": "EXPLICIT",
        "reporting_period_text": "Current product offering as of the observation date.",
    }
    with repo._connect() as connection:
        for subject in ("payment-maker", "payment-checker"):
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
            ("company-1", "Example Payments", "https://example.com", now),
        )
        connection.execute(
            """INSERT INTO crypto_payment_metric_claims(
                   company_id,source_url,claim_type,raw_value_text,
                   normalized_numeric_value,unit,observed_at,claim_json,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("company-1", "https://example.com/payments", "PAYMENT_VALUE_CLAIM",
             "Stablecoin payment infrastructure", "1", "product", now,
             json.dumps(claim), now),
        )
    return repo, now


def test_payment_claim_review_request_approval_creates_evidence_metric_and_review_atomically(tmp_path):
    repo, observed = seeded_repository(tmp_path)
    created = create_review_action_request(
        repo, principal("payment-maker"), operation="payment_claim.review",
        payload={
            "company_id": "company-1", "claim_id": 1,
            "decision": "APPROVE_AS_METRIC", "metric_name": "crypto_payment_fit",
            "metric_value": 78.0,
            "evidence_claim": "crypto_payment_product_or_infrastructure",
            "observed_at": observed, "method": "Reviewer-scored product fit based on explicit source evidence.",
            "evidence_confidence": 0.9,
            "notes": "Official product claim and explicit reporting period reviewed.",
        },
        notes="Maker submits the first-party payment claim for independent review.",
        idempotency_key="payment-maker-request-0001",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal("payment-checker"), request_id=request_id,
        decision="APPROVE", notes="Checker independently reviewed the first-party payment claim and its evidence.",
        idempotency_key="payment-checker-decision-0001",
    )
    assert result["response"]["decision"] == "APPROVE_AS_METRIC"
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        review_row = connection.execute(
            "SELECT decision,reviewer FROM crypto_payment_metric_claim_reviews"
        ).fetchone()
        evidence = connection.execute("SELECT claim,confidence FROM evidence").fetchone()
        metric = connection.execute("SELECT metric_name,value,reviewed_by FROM reviewed_commercial_metrics").fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "payment-checker"
        assert review_row["decision"] == "APPROVE_AS_METRIC"
        assert review_row["reviewer"] == "payment-checker"
        assert evidence["claim"] == "crypto_payment_product_or_infrastructure"
        assert evidence["confidence"] == 0.9
        assert metric["metric_name"] == "crypto_payment_fit"
        assert metric["value"] == 78.0
        assert metric["reviewed_by"] == "payment-checker"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2
