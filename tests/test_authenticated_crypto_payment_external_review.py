from datetime import datetime, timedelta, timezone

from bd_master.auth.entra import ReviewerPrincipal
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository
from bd_master.research.crypto_payment_external_corroboration import assess_external_payment_claims
from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "payment-external-review.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("external-maker", "external-checker"):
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
            ("company-1", "Example Pay Services", "https://examplepayservices.com", now),
        )
    first_party = extract_crypto_payment_metric_claims(
        {
            "purpose": "product",
            "source_url": "https://examplepayservices.com/payments",
            "page_title": "Payments",
            "extracted_text": "During Q1 2026, we processed USD 2.5 million in merchant payments.",
            "retrieved_at": now,
            "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        },
        official_website="https://examplepayservices.com",
    )
    repo.save_crypto_payment_metric_claims("company-1", first_party, actor="research_automation")
    first_party_records = repo.list_crypto_payment_metric_claims("company-1")
    candidate = assess_external_payment_claims(
        {"company_id": "company-1", "name": "Example Pay Services"},
        "https://examplepayservices.com",
        {
            "source_url": "https://news.example.org/story",
            "page_title": "Example Pay Services payment growth",
            "extracted_text": "During Q1 2026, Example Pay Services processed USD 2.5 million in merchant payments.",
            "retrieved_at": now,
        },
        first_party_records,
    )
    corroboration_id = repo.save_crypto_payment_external_corroboration(
        "company-1", candidate, actor="research_automation",
    )
    return repo, corroboration_id


def test_external_payment_corroboration_requires_independent_checker_and_explicit_period(tmp_path):
    repo, corroboration_id = seeded_repository(tmp_path)
    published_at = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    created = create_review_action_request(
        repo, principal("external-maker"), operation="crypto_payment_corroboration.review",
        payload={
            "company_id": "company-1", "corroboration_id": corroboration_id,
            "decision": "APPROVE_AS_METRIC", "claim_index": 0,
            "published_at": published_at, "metric_value": 85,
            "method": "Independent article publication date, publisher, company identity, and Q1 period checked.",
            "evidence_confidence": 0.9,
            "notes": "Publisher and explicit Q1 amount/unit/period independently verified.",
        },
        notes="Maker proposes externally corroborated payment activity for review.",
        idempotency_key="external-payment-maker-request",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal("external-checker"), request_id=request_id,
        decision="APPROVE", notes="Checker independently verified the publisher, period, amount, and company attribution.",
        idempotency_key="external-payment-checker-decision",
        confirmations={
            "company_attribution_confirmed": True,
            "period_match_confirmed": True,
            "independent_publisher_confirmed": True,
            "publication_date_confirmed": True,
        },
    )
    assert result["response"]["decision"] == "APPROVE_AS_METRIC"
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        review = connection.execute(
            "SELECT decision,reviewer,selected_claim_index FROM crypto_payment_external_corroboration_reviews"
        ).fetchone()
        evidence = connection.execute(
            "SELECT claim,confidence,observed_at FROM evidence"
        ).fetchone()
        metric = connection.execute(
            "SELECT metric_name,value,reviewed_by FROM reviewed_commercial_metrics"
        ).fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "external-checker"
        assert review["decision"] == "APPROVE_AS_METRIC"
        assert review["reviewer"] == "external-checker"
        assert review["selected_claim_index"] == 0
        assert evidence["claim"] == "verified_payment_activity"
        assert evidence["confidence"] == 0.9
        assert evidence["observed_at"] == published_at
        assert metric["metric_name"] == "payment_activity"
        assert metric["value"] == 85
        assert metric["reviewed_by"] == "external-checker"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2
    qualification_payload = build_reviewed_evidence_payload(
        repo, "company-1", "crypto_payments",
        repo.list_reviewed_commercial_metrics("company-1", "crypto_payments"),
    )
    assert "payment_activity" in qualification_payload["commercial_metrics"]
    assert any(item["claim"] == "verified_payment_activity" for item in qualification_payload["evidence"])


def test_external_payment_corroboration_rejects_without_creating_evidence_or_metric(tmp_path):
    repo, corroboration_id = seeded_repository(tmp_path)
    created = create_review_action_request(
        repo, principal("external-maker"), operation="crypto_payment_corroboration.review",
        payload={
            "company_id": "company-1", "corroboration_id": corroboration_id,
            "decision": "REJECT", "notes": "The publication could not be independently verified.",
        },
        notes="Maker requests rejection because independent publication verification failed.",
        idempotency_key="external-payment-reject-request",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal("external-checker"), request_id=request_id,
        decision="APPROVE", notes="Checker independently confirms the proposed rejection.",
        idempotency_key="external-payment-reject-decision",
    )
    assert result["response"]["decision"] == "REJECT"
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 0
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?", (request_id,)
        ).fetchone()[0] == "APPROVED"


def test_unlinked_direct_payment_activity_rows_cannot_pass_qualification(tmp_path):
    repo, _ = seeded_repository(tmp_path)
    now = datetime.now(timezone.utc).isoformat()
    source_url = "https://news.example.org/story"
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            ("company-1", "crypto_payments", "news.example.org", source_url,
             "verified_payment_activity",
             "Example Pay Services processed USD 2.5 million in merchant payments.",
             now, 0.9),
        )
        connection.execute(
            """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            ("company-1", "crypto_payments", "payment_activity", 85,
             source_url, now, "legacy direct insert", "forged-reviewer",
             now, now),
        )
    payload = build_reviewed_evidence_payload(
        repo, "company-1", "crypto_payments",
        repo.list_reviewed_commercial_metrics("company-1", "crypto_payments"),
    )
    assert "payment_activity" not in payload["commercial_metrics"]
    assert any(
        item["reason"] == "MISSING_APPROVED_EXTERNAL_PAYMENT_CORROBORATION_REVIEW"
        for item in payload["stale_evidence"]
    )
    assert any(
        item["reason"] == "MISSING_APPROVED_EXTERNAL_PAYMENT_CORROBORATION_REVIEW"
        for item in payload["stale_metrics"]
    )
