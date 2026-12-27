from datetime import datetime, timezone
import sqlite3

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_requests import (
    _SUPPORTED, create_review_action_request, decide_review_action_request,
    list_pending_review_action_requests,
)
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
MAKER = "maker-subject"
CHECKER = "checker-subject"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "review-requests.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in (MAKER, CHECKER, "other-checker"):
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
                (ISSUER, subject, "companies:promote", now, "bootstrap"),
            )
        connection.execute(
            """INSERT INTO discovery_signals(
                   signal_id,pipeline,source_name,feed_url,article_url,title,
                   summary,observed_at,review_state
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("signal-1", "market_making_hft", "feed", "https://feed.example/rss",
             "https://publisher.example/story", "Example story", "", now, "IN_REVIEW"),
        )
    return repo


def request(repo, *, key="maker-request-key-0001", website="https://example.com",
            evidence_url="https://example.com/about"):
    return create_review_action_request(
        repo, principal(MAKER), operation="signal.promote",
        payload={
            "signal_id": "signal-1", "company_name": "Example Markets",
            "website": website,
            "first_party_evidence_url": evidence_url,
            "first_party_evidence_excerpt": "The official company page identifies Example Markets.",
            "country": "NG",
        },
        notes="Maker proposes promotion after first-party identity review.",
        idempotency_key=key,
    )


def test_request_is_persisted_without_performing_domain_mutation(tmp_path):
    repo = seeded_repository(tmp_path)
    result = request(repo)
    assert result["response"]["status"] == "PENDING"
    with repo._connect() as connection:
        row = connection.execute(
            "SELECT maker_subject,operation,status FROM review_action_requests"
        ).fetchone()
        assert tuple(row) == (MAKER, "signal.promote", "PENDING")
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_checker_approval_commits_domain_mutation_and_request_decision_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    created = request(repo)
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
        idempotency_key="checker-approval-key-0001", notes="Checker independently reviewed the promotion evidence and request.",
    )
    replay = decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
        idempotency_key="checker-approval-key-0001",
        notes="Checker independently reviewed the promotion evidence and request.",
    )
    assert replay["replayed"] is True
    assert replay["response"] == result["response"]
    assert result["response"]["status"] == "REVIEW_REQUIRED"
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        signal = connection.execute(
            "SELECT review_state,reviewed_by,company_id FROM discovery_signals WHERE signal_id='signal-1'"
        ).fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == CHECKER
        assert signal["review_state"] == "PROMOTED_TO_COMPANY"
        assert signal["reviewed_by"] == CHECKER
        assert signal["company_id"] is not None
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_maker_cannot_approve_own_persisted_request(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        decide_review_action_request(
            repo, principal(MAKER), request_id=request_id, decision="APPROVE",
            idempotency_key="self-approval-key-0001", notes="Checker independently reviewed the promotion evidence and request.",
        )
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?", (request_id,)
        ).fetchone()[0] == "PENDING"
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0


def test_checker_rejection_is_audited_and_does_not_mutate_company(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="REJECT",
        idempotency_key="checker-rejection-key-0001", notes="Insufficient evidence.",
    )
    assert result["response"]["status"] == "REJECTED"
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?", (request_id,)
        ).fetchone()[0] == "REJECTED"
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_approved_request_cannot_be_decided_by_a_different_checker(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
        idempotency_key="checker-approval-key-0002", notes="Checker independently reviewed the promotion evidence and request.",
    )
    with pytest.raises(ReviewerAuthorizationError, match="no longer pending"):
        decide_review_action_request(
            repo, principal("other-checker"), request_id=request_id, decision="APPROVE",
            idempotency_key="different-checker-key-0001", notes="Checker independently reviewed the promotion evidence and request.",
        )

def test_request_creation_is_idempotent_and_payload_is_immutable(tmp_path):
    repo = seeded_repository(tmp_path)
    first = request(repo)
    replay = request(repo)
    assert replay["replayed"] is True
    assert replay["response"]["request_id"] == first["response"]["request_id"]
    assert replay["response"]["operation"] == first["response"]["operation"] == "signal.promote"
    assert replay["response"]["status"] == "PENDING"
    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE review_action_requests SET payload_json='{}' WHERE request_id=?",
                (first["response"]["request_id"],),
            )
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_request_rejects_unknown_or_reserved_payload_fields(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="unsupported fields"):
        create_review_action_request(
            repo, principal(MAKER), operation="signal.promote",
            payload={
                "signal_id": "signal-1", "company_name": "Example",
                "website": "https://example.com",
                "first_party_evidence_url": "https://example.com/about",
                "first_party_evidence_excerpt": "Exact source",
                "caller_supplied_maker_subject": "someone-else",
            },
            idempotency_key="invalid-request-key-001",
        )

def test_pending_request_queue_is_filtered_by_reviewer_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    created = request(repo)
    queue = list_pending_review_action_requests(repo, principal(CHECKER))
    assert queue["count"] == 1
    assert queue["requests"][0]["request_id"] == created["response"]["request_id"]
    assert queue["requests"][0]["maker_subject"] == MAKER


def test_pending_request_queue_rejects_reviewer_without_operation_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)""",
            (ISSUER, "read-only", TENANT, now, now),
        )
    with pytest.raises(ReviewerAuthorizationError, match="no capability"):
        list_pending_review_action_requests(repo, principal("read-only"))



def test_database_operation_constraint_matches_service_allowlist(tmp_path):
    repo = seeded_repository(tmp_path)
    with repo._connect() as connection:
        schema = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='review_action_requests'"
        ).fetchone()["sql"]
    constrained = {
        operation for operation in _SUPPORTED
        if f"'{operation}'" in schema
    }
    assert constrained == set(_SUPPORTED)



def test_maker_cannot_supply_checker_only_hft_attestations(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="unsupported fields"):
        create_review_action_request(
            repo, principal(MAKER), operation="hft_corroboration.review",
            payload={
                "company_id": "company-1",
                "corroboration_id": 7,
                "decision": "APPROVE_AS_EVIDENCE",
                "claim_category": "MARKET_MAKING",
                "metric_name": "liquidity_and_trading_activity",
                "metric_value": 84,
                "method": "Independent analyst rubric review.",
                "evidence_confidence": 0.88,
                "company_attribution_confirmed": True,
            },
            idempotency_key="hft-maker-attestation-denied-01",
        )



def test_pending_review_queue_rechecks_live_capability_grants(tmp_path):
    repo = seeded_repository(tmp_path)
    request(repo)
    with repo._connect() as connection:
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
            (ISSUER, CHECKER),
        )
    with pytest.raises(ReviewerAuthorizationError):
        list_pending_review_action_requests(repo, principal(CHECKER))



def test_review_payload_operation_schema_has_no_duplicate_keys():
    import ast
    import inspect
    import bd_master.auth.review_requests as review_requests

    module = ast.parse(inspect.getsource(review_requests))
    assignment = next(
        node for node in module.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_PAYLOAD_FIELDS"
                for target in node.targets)
    )
    keys = [key.value for key in assignment.value.keys if isinstance(key, ast.Constant)]
    assert len(keys) == len(set(keys))



def test_every_persisted_review_operation_has_maker_checker_policy():
    from bd_master.auth.policy import MAKER_CHECKER_OPERATIONS, REVIEW_OPERATION_CAPABILITIES
    from bd_master.auth.review_requests import _SUPPORTED

    assert set(_SUPPORTED).issubset(REVIEW_OPERATION_CAPABILITIES)
    assert set(_SUPPORTED).issubset(MAKER_CHECKER_OPERATIONS)



def test_signal_promotion_approval_requires_checker_authored_notes(tmp_path):
    repo = seeded_repository(tmp_path)
    created = request(repo)
    request_id = created["response"]["request_id"]
    with pytest.raises(ValueError, match="at least 10 characters"):
        decide_review_action_request(
            repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
            idempotency_key="checker-no-notes-key-0001",
        )
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()["status"] == "PENDING"
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1



def test_maker_request_rejects_signed_urls_before_audit_or_persistence(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="credential or signed-URL"):
        request(repo, website="https://example.com/?access_token=private-value")
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM review_action_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
