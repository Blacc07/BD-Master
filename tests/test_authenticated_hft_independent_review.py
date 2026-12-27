from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import review_hft_independent_evidence
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
CHECKER = "hft-checker"
MAKER = "hft-maker"


def principal(subject=CHECKER):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft-independent-review.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in (CHECKER, MAKER):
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
                (ISSUER, subject, "evidence:review", now, "security-admin"),
            )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example HFT", "https://example.com", now),
        )
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,
                   observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            ("company-1", "market_making_hft", "Independent source",
             "https://exchange.example/proof", "company_exchange_account_control",
             "Public independent evidence for account control.", now, 0.8),
        )
    return repo


def review(repo, *, maker=(ISSUER, MAKER), key="hft-independent-review-key-0001",
           source_url="https://exchange.example/proof"):
    return review_hft_independent_evidence(
        repo, principal(), maker_principal_id=maker,
        company_id="company-1", pipeline="market_making_hft",
        claim="company_exchange_account_control",
        source_url=source_url,
        notes="Independent source and exact company attribution checked.",
        company_attribution_confirmed=True,
        claim_attribution_confirmed=True,
        source_independence_confirmed=True,
        idempotency_key=key,
    )


def test_hft_independent_review_requires_checker_and_persists_outbox_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review(repo)
    assert result["replayed"] is False
    with repo._connect() as connection:
        review_row = connection.execute(
            "SELECT reviewer,company_attribution_confirmed,claim_attribution_confirmed,source_independence_confirmed FROM hft_independent_evidence_reviews"
        ).fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
    assert review_row["reviewer"] == CHECKER
    assert review_row["company_attribution_confirmed"] == 1
    assert review_row["claim_attribution_confirmed"] == 1
    assert review_row["source_independence_confirmed"] == 1
    assert event["actor_subject"] == CHECKER


def test_hft_independent_review_idempotent_replay_does_not_duplicate_attestation(tmp_path):
    repo = seeded_repository(tmp_path)
    first = review(repo)
    second = review(repo)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM hft_independent_evidence_reviews").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_hft_independent_review_rejects_self_approval_and_wrong_source_domain(tmp_path):
    repo = seeded_repository(tmp_path)
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,
                   observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            ("company-1", "market_making_hft", "Independent source",
             "https://sub.example.com/proof", "company_exchange_account_control",
             "Public independent evidence for account control.", now, 0.8),
        )
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        review(repo, maker=(ISSUER, CHECKER))
    with pytest.raises(ValueError, match="outside the company's official domain"):
        review_hft_independent_evidence(
            repo, principal(), maker_principal_id=(ISSUER, MAKER),
            company_id="company-1", pipeline="market_making_hft",
            claim="company_exchange_account_control",
            source_url="https://sub.example.com/proof",
            notes="Independent source and exact company attribution checked.",
            company_attribution_confirmed=True,
            claim_attribution_confirmed=True,
            source_independence_confirmed=True,
            idempotency_key="hft-independent-review-key-0002",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM hft_independent_evidence_reviews").fetchone()[0] == 0


def test_hft_independent_review_rejects_missing_exact_evidence(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(KeyError, match="exact company"):
        review_hft_independent_evidence(
            repo, principal(), maker_principal_id=(ISSUER, MAKER),
            company_id="company-1", pipeline="market_making_hft",
            claim="verified_company_trading_activity",
            source_url="https://exchange.example/proof",
            notes="Independent source and exact company attribution checked.",
            company_attribution_confirmed=True,
            claim_attribution_confirmed=True,
            source_independence_confirmed=True,
            idempotency_key="hft-independent-review-key-0003",
        )


def test_hft_independent_review_request_approval_completes_persisted_maker_action(tmp_path):
    repo = seeded_repository(tmp_path)
    created = create_review_action_request(
        repo, principal(MAKER), operation="hft_independent_evidence.review",
        payload={
            "company_id": "company-1", "pipeline": "market_making_hft",
            "claim": "company_exchange_account_control",
            "source_url": "https://exchange.example/proof",
            "notes": "Independent source and exact company attribution checked.",
        },
        notes="Maker submits the independent source attestation for review.",
        idempotency_key="hft-maker-request-0001",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
        notes="Checker independently verifies company, claim, and source independence.",
        idempotency_key="hft-checker-decision-0001",
        confirmations={
            "company_attribution_confirmed": True,
            "claim_attribution_confirmed": True,
            "source_independence_confirmed": True,
        },
    )
    assert result["response"]["claim"] == "company_exchange_account_control"
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        review_row = connection.execute(
            "SELECT reviewer FROM hft_independent_evidence_reviews"
        ).fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == CHECKER
        assert review_row["reviewer"] == CHECKER
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2



def test_hft_independent_review_rejects_signed_source_url_before_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="credential or signed-URL"):
        review(repo, source_url="https://exchange.example/proof?access_token=private-value")
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM hft_independent_evidence_reviews").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
