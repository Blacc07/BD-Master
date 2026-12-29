from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import review_public_contact_candidate
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject="contact-checker"):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path, *, grant_checker=True, filename="contact-review.sqlite3"):
    repo = SQLiteRepository(tmp_path / filename)
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("contact-maker", "contact-checker"):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (ISSUER, subject, TENANT, now, now),
            )
            if subject == "contact-maker" or grant_checker:
                connection.execute(
                    """INSERT INTO reviewer_capabilities(
                           issuer,subject,capability,granted_at,granted_by
                       ) VALUES(?,?,?,?,?)""",
                    (ISSUER, subject, "contacts:review", now, "security-admin"),
                )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example Co", "https://example.com", now),
        )
        connection.execute(
            """INSERT INTO public_contact_candidates(
                   company_id,full_name,role,email,source_url,source_type,
                   retrieved_at,candidate_json,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("company-1", "Alex Example", "Chief Executive Officer", None,
             "https://example.com/about", "SCHEMA_ORG_PERSON_JSON_LD",
             now, '{"record_type":"Person"}', now),
        )
    return repo


def review(repo, *, decision="APPROVE_AS_CONTACT", key="contact-review-key-0001",
           checker="contact-checker", maker=(ISSUER, "contact-maker")):
    return review_public_contact_candidate(
        repo, principal(checker), maker_principal_id=maker,
        company_id="company-1", candidate_id=1, decision=decision,
        notes="Public source and professional identity reviewed.",
        idempotency_key=key,
    )


def test_contact_review_approval_uses_checker_and_writes_contact_and_outbox_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review(repo)
    assert result["replayed"] is False
    assert result["response"]["contact_inserted"] is True
    with repo._connect() as connection:
        contact = connection.execute("SELECT * FROM contacts").fetchone()
        decision = connection.execute("SELECT * FROM public_contact_candidate_reviews").fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
        legacy_events = connection.execute("SELECT count(*) FROM audit_events").fetchone()[0]
    assert contact["full_name"] == "Alex Example"
    assert decision["reviewed_by"] == "contact-checker"
    assert event["actor_subject"] == "contact-checker"
    assert legacy_events == 0


def test_contact_review_replay_does_not_duplicate_contact_or_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    first = review(repo)
    second = review(repo)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM public_contact_candidate_reviews").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_contact_review_rejection_does_not_create_contact(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review(repo, decision="REJECT")
    assert result["response"]["contact_inserted"] is False
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM contacts").fetchone()[0] == 0
        assert connection.execute("SELECT decision FROM public_contact_candidate_reviews").fetchone()[0] == "REJECT"


def test_contact_review_requires_distinct_maker_checker_and_live_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        review(repo, checker="contact-maker")
    repo2 = seeded_repository(tmp_path, grant_checker=False, filename="contact-no-grant.sqlite3")
    with pytest.raises(ReviewerAuthorizationError):
        review(repo2)


def test_contact_review_rejects_missing_candidate_without_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(KeyError, match="Unknown public contact candidate"):
        review_public_contact_candidate(
            repo, principal(), maker_principal_id=(ISSUER, "contact-maker"),
            company_id="company-1", candidate_id=99, decision="REJECT",
            notes="", idempotency_key="contact-review-key-0002",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0


def test_contact_review_request_approval_completes_request_with_contact_atomically(tmp_path):
    repo = seeded_repository(tmp_path, filename="contact-request.sqlite3")
    created = create_review_action_request(
        repo, principal("contact-maker"), operation="public_contact.review",
        payload={
            "company_id": "company-1", "candidate_id": 1,
            "decision": "APPROVE_AS_CONTACT",
            "notes": "Public source and professional identity independently reviewed.",
        },
        notes="Maker submits candidate for independent contact approval.",
        idempotency_key="contact-maker-request-0001",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal("contact-checker"), request_id=request_id,
        decision="APPROVE", notes="Checker verified this is an explicitly published professional contact.",
        idempotency_key="contact-checker-decision-0001",
    )
    assert result["response"]["contact_inserted"] is True
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        contact = connection.execute("SELECT full_name FROM contacts").fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "contact-checker"
        assert contact["full_name"] == "Alex Example"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2
