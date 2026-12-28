from datetime import datetime, timezone
import json

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import review_first_party_verification
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository
from bd_master.qualification.first_party_verification import SOURCE_RELIABILITY


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
MAKER = "first-party-maker"
CHECKER = "first-party-checker"


def principal(subject=CHECKER):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path, *, grant_checker=True, filename="first-party-review.sqlite3"):
    repo = SQLiteRepository(tmp_path / filename)
    now = datetime.now(timezone.utc).isoformat()
    claim = {
        "claim": "company_identity_and_first_party_presence",
        "source_name": "Recorded company first-party website",
        "source_url": "https://example.com/about",
        "excerpt": "Example Market Makers",
        "observed_at": now,
        "source_reliability": SOURCE_RELIABILITY,
        "verification_basis": "Exact recorded company name on recorded official HTTPS domain",
    }
    assessment = {
        "status": "SOURCE_AND_IDENTITY_VERIFIED",
        "company_id": "company-1",
        "pipeline": "market_making_hft",
        "source_url": "https://example.com/about",
        "qualification_usable": False,
        "commercial_metrics": {},
        "verified_claims": [claim],
    }
    with repo._connect() as connection:
        for subject in (MAKER, CHECKER):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (ISSUER, subject, TENANT, now, now),
            )
            if subject == MAKER or grant_checker:
                connection.execute(
                    """INSERT INTO reviewer_capabilities(
                           issuer,subject,capability,granted_at,granted_by
                       ) VALUES(?,?,?,?,?)""",
                    (ISSUER, subject, "evidence:review", now, "security-admin"),
                )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example Market Makers", "https://example.com", now),
        )
        connection.execute(
            """INSERT INTO first_party_verification_assessments(
                   company_id,pipeline,source_url,retrieved_at,assessment_status,
                   verified_claim_count,assessment_json,created_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            ("company-1", "market_making_hft", "https://example.com/about", now,
             "SOURCE_AND_IDENTITY_VERIFIED", 1, json.dumps(assessment), now),
        )
    return repo


def review(repo, *, decision="APPROVE_AS_EVIDENCE", key="first-party-review-key-0001",
           checker=CHECKER, maker=(ISSUER, MAKER),
           notes="Official source identity and claim attribution independently checked."):
    return review_first_party_verification(
        repo, principal(checker), maker_principal_id=maker,
        company_id="company-1", assessment_id=1, decision=decision,
        source_identity_confirmed=True, claim_attribution_confirmed=True,
        notes=notes,
        idempotency_key=key,
    )


def test_first_party_review_approval_uses_checker_and_writes_evidence_and_outbox_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review(repo)
    assert result["replayed"] is False
    assert result["response"]["evidence_count"] == 1
    with repo._connect() as connection:
        decision = connection.execute("SELECT reviewer,decision,evidence_count FROM first_party_verification_reviews").fetchone()
        evidence = connection.execute("SELECT * FROM evidence").fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
        legacy_events = connection.execute("SELECT count(*) FROM audit_events").fetchone()[0]
    assert decision["reviewer"] == CHECKER
    assert decision["decision"] == "APPROVE_AS_EVIDENCE"
    assert evidence["source_url"] == "https://example.com/about"
    assert event["actor_subject"] == CHECKER
    assert legacy_events == 0


def test_first_party_review_replay_does_not_duplicate_evidence_or_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    first = review(repo)
    second = review(repo)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM first_party_verification_reviews").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_first_party_review_rejection_does_not_publish_evidence(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review(repo, decision="REJECT", key="first-party-review-key-0002")
    assert result["response"]["evidence_count"] == 0
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT decision FROM first_party_verification_reviews").fetchone()[0] == "REJECT"


def test_first_party_review_requires_distinct_maker_checker_and_live_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        review(repo, checker=MAKER)
    repo2 = seeded_repository(tmp_path, grant_checker=False, filename="first-party-no-grant.sqlite3")
    with pytest.raises(ReviewerAuthorizationError):
        review(repo2)


def test_first_party_review_request_persists_maker_and_checker_in_atomic_decision(tmp_path):
    repo = seeded_repository(tmp_path, filename="first-party-request.sqlite3")
    created = create_review_action_request(
        repo, principal(MAKER), operation="first_party_verification.review",
        payload={
            "company_id": "company-1", "assessment_id": 1,
            "decision": "APPROVE_AS_EVIDENCE",
        },
        notes="Maker confirms official identity and claim attribution for independent review.",
        idempotency_key="first-party-maker-request-001",
    )
    request_id = created["response"]["request_id"]
    result = decide_review_action_request(
        repo, principal(CHECKER), request_id=request_id, decision="APPROVE", notes="Checker independently reviewed source identity and claim attribution.",
        idempotency_key="first-party-checker-decision-001",
        confirmations={
            "source_identity_confirmed": True,
            "claim_attribution_confirmed": True,
        },
    )
    assert result["response"]["evidence_count"] == 1
    with repo._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        review_row = connection.execute(
            "SELECT reviewer,notes FROM first_party_verification_reviews"
        ).fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == CHECKER
        assert review_row["reviewer"] == CHECKER
        assert review_row["notes"].startswith("Checker independently reviewed")
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2



def test_first_party_approval_requires_checker_notes_not_maker_notes(tmp_path):
    repo = seeded_repository(tmp_path, filename="first-party-checker-notes.sqlite3")
    created = create_review_action_request(
        repo, principal(MAKER), operation="first_party_verification.review",
        payload={"company_id": "company-1", "assessment_id": 1,
                 "decision": "APPROVE_AS_EVIDENCE"},
        notes="Maker-provided narrative must not become checker review notes.",
        idempotency_key="first-party-maker-notes-001",
    )
    request_id = created["response"]["request_id"]
    with pytest.raises(ValueError, match="Checker decision notes are required"):
        decide_review_action_request(
            repo, principal(CHECKER), request_id=request_id, decision="APPROVE",
            idempotency_key="first-party-no-checker-notes-01",
            confirmations={
                "source_identity_confirmed": True,
                "claim_attribution_confirmed": True,
            },
        )
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?", (request_id,)
        ).fetchone()[0] == "PENDING"
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM first_party_verification_reviews").fetchone()[0] == 0



@pytest.mark.parametrize("notes", ["too short", "x" * 2001])
def test_first_party_review_rejects_missing_or_oversized_checker_rationale(tmp_path, notes):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ValueError, match="between 20 and 2000 characters"):
        review(repo, notes=notes)
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM first_party_verification_reviews").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
