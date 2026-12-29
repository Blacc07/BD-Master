from datetime import datetime, timezone
import sqlite3

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import review_hft_external_corroboration
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.hft_external_corroboration import assess_hft_external_article


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
MAKER = "hft-maker"
CHECKER = "hft-checker"


def principal(subject=CHECKER):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def setup_candidate(tmp_path, *, grant_checker=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    repository = SQLiteRepository(tmp_path / "protected-hft-corroboration.sqlite3")
    registered = Company("Example Markets", "https://company.example.com")
    repository.save_company(registered)
    candidate = assess_hft_external_article(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        {
            "source_url": "https://industry.example.net/story/example-markets",
            "page_title": "Example Markets expands institutional market-making",
            "extracted_text": "Example Markets provides market making and liquidity provision for institutional digital asset venues.",
            "retrieved_at": "2026-12-23T10:00:00+00:00",
            "published_at": "2026-12-22T09:00:00Z",
        },
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    candidate_id = repository.save_hft_external_corroboration(registered.company_id, candidate)
    now = datetime.now(timezone.utc).isoformat()
    with repository._connect() as connection:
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
    return repository, registered, candidate_id


def perform(repository, registered, candidate_id, *, decision="APPROVE_AS_EVIDENCE",
            key="hft-corroboration-key-01", checker=CHECKER):
    return review_hft_external_corroboration(
        repository, principal(checker), maker_principal_id=(ISSUER, MAKER),
        company_id=registered.company_id, corroboration_id=candidate_id,
        decision=decision, claim_category="MARKET_MAKING",
        metric_name="liquidity_and_trading_activity", metric_value=84,
        method="Independent analyst rubric review of the public article.",
        evidence_confidence=0.88, company_attribution_confirmed=True,
        activity_claim_attribution_confirmed=True,
        independent_publisher_confirmed=True,
        notes="Publisher ownership and company attribution checked.",
        idempotency_key=key,
    )


def test_protected_hft_corroboration_review_writes_evidence_metric_and_outbox_atomically(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    result = perform(repository, registered, candidate_id)
    assert result["replayed"] is False
    assert result["response"]["decision"] == "APPROVE_AS_EVIDENCE"
    assert result["response"]["metric_id"] is not None
    assert result["response"]["evidence_id"] is not None
    with repository._connect() as connection:
        assert connection.execute("SELECT count(*) FROM hft_external_corroboration_reviews").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 1
        event = connection.execute("SELECT actor_subject FROM audit_outbox_events").fetchone()
        assert event["actor_subject"] == CHECKER
        assert connection.execute("SELECT count(*) FROM audit_events WHERE action='hft_external_corroboration_reviewed'").fetchone()[0] == 0


def test_protected_hft_corroboration_review_replay_does_not_duplicate_writes(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    first = perform(repository, registered, candidate_id)
    second = perform(repository, registered, candidate_id)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repository._connect() as connection:
        assert connection.execute("SELECT count(*) FROM hft_external_corroboration_reviews").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_protected_hft_corroboration_rejection_does_not_create_evidence_or_metrics(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    result = perform(repository, registered, candidate_id, decision="REJECT", key="hft-corroboration-key-02")
    assert result["response"]["decision"] == "REJECT"
    assert result["response"]["evidence_id"] is None
    assert result["response"]["metric_id"] is None
    with repository._connect() as connection:
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_protected_hft_corroboration_requires_maker_checker_and_checker_grant(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        perform(repository, registered, candidate_id, checker=MAKER)
    repository2, registered2, candidate_id2 = setup_candidate(tmp_path / "no-grant", grant_checker=False)
    with pytest.raises(ReviewerAuthorizationError):
        perform(repository2, registered2, candidate_id2)


def test_hft_corroboration_runs_through_persisted_maker_checker_request(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    maker = principal(MAKER)
    proposal = create_review_action_request(
        repository, maker, operation="hft_corroboration.review",
        payload={
            "company_id": registered.company_id,
            "corroboration_id": candidate_id,
            "decision": "APPROVE_AS_EVIDENCE",
            "claim_category": "MARKET_MAKING",
            "metric_name": "liquidity_and_trading_activity",
            "metric_value": 84,
            "method": "Independent analyst rubric review of the public article.",
            "evidence_confidence": 0.88,
            "notes": "Publisher ownership and company attribution checked.",
        },
        notes="Review the external publisher and article attribution.",
        idempotency_key="hft-maker-proposal-001",
    )
    assert proposal["response"]["status"] == "PENDING"
    decision = decide_review_action_request(
        repository, principal(CHECKER), request_id=proposal["response"]["request_id"],
        decision="APPROVE", notes="Independent checker approval.",
        idempotency_key="hft-checker-decision-001",
        confirmations={
            "company_attribution_confirmed": True,
            "activity_claim_attribution_confirmed": True,
            "independent_publisher_confirmed": True,
        },
    )
    assert decision["response"]["decision"] == "APPROVE_AS_EVIDENCE"
    with repository._connect() as connection:
        request = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (proposal["response"]["request_id"],),
        ).fetchone()
        assert request["status"] == "APPROVED"
        assert request["decided_by_subject"] == CHECKER
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_hft_checker_must_supply_explicit_independence_confirmations(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    proposal = create_review_action_request(
        repository, principal(MAKER), operation="hft_corroboration.review",
        payload={
            "company_id": registered.company_id,
            "corroboration_id": candidate_id,
            "decision": "APPROVE_AS_EVIDENCE",
            "claim_category": "MARKET_MAKING",
            "metric_name": "liquidity_and_trading_activity",
            "metric_value": 84,
            "method": "Independent analyst rubric review of the public article.",
            "evidence_confidence": 0.88,
            "notes": "Publisher ownership and company attribution checked.",
        },
        idempotency_key="hft-invalid-maker-proposal-01",
    )
    with pytest.raises(ValueError, match="Checker must explicitly confirm"):
        decide_review_action_request(
            repository, principal(CHECKER),
            request_id=proposal["response"]["request_id"],
            decision="APPROVE",
            idempotency_key="hft-missing-checker-confirmation-01",
            confirmations={
                "company_attribution_confirmed": True,
                "activity_claim_attribution_confirmed": True,
                "independent_publisher_confirmed": False,
            },
        )
    with repository._connect() as connection:
        assert connection.execute(
            "SELECT status FROM review_action_requests WHERE request_id=?",
            (proposal["response"]["request_id"],),
        ).fetchone()[0] == "PENDING"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_hft_corroboration_metric_conflict_rolls_back_prior_evidence_insert_and_outbox(tmp_path):
    repository, registered, candidate_id = setup_candidate(tmp_path)
    with repository._connect() as connection:
        connection.execute(
            """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                registered.company_id, "market_making_hft",
                "liquidity_and_trading_activity", 10,
                "https://industry.example.net/story/example-markets",
                "2026-12-22T09:00:00+00:00", "Conflicting legacy metric",
                "legacy-reviewer", "2026-12-23T00:00:00+00:00",
                "2026-12-23T00:00:00+00:00",
            ),
        )
    with pytest.raises(ValueError, match="metric conflicts"):
        perform(repository, registered, candidate_id)
    with repository._connect() as connection:
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM hft_external_corroboration_reviews").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM reviewed_commercial_metrics").fetchone()[0] == 1
