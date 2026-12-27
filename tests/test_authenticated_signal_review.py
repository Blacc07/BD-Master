from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import review_discovery_signal
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject="reviewer-subject"):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path, *, grant=True):
    repo = SQLiteRepository(tmp_path / "signal-review.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)""",
            (ISSUER, "reviewer-subject", TENANT, now, now),
        )
        if grant:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, "reviewer-subject", "signals:review", now, "security-admin"),
            )
        connection.execute(
            """INSERT INTO discovery_signals(
                   signal_id,pipeline,source_name,feed_url,article_url,title,
                   summary,observed_at,review_state
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("signal-1", "market_making_hft", "feed", "https://feed.example/rss",
             "https://publisher.example/story", "Example story", "",
             now, "NEW"),
        )
    return repo


def test_signal_review_uses_verified_identity_and_commits_audit_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    result = review_discovery_signal(
        repo, principal(), signal_id="signal-1", target_state="IN_REVIEW",
        notes="Analyst opened review", idempotency_key="signal-review-key-0001",
    )
    assert result["replayed"] is False
    assert result["response"]["from"] == "NEW"
    assert result["response"]["to"] == "IN_REVIEW"
    with repo._connect() as connection:
        signal = connection.execute(
            "SELECT review_state,reviewed_by FROM discovery_signals WHERE signal_id='signal-1'"
        ).fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
        legacy_events = connection.execute("SELECT count(*) FROM audit_events").fetchone()[0]
    assert signal["review_state"] == "IN_REVIEW"
    assert signal["reviewed_by"] == "reviewer-subject"
    assert event["actor_issuer"] == ISSUER
    assert event["actor_subject"] == "reviewer-subject"
    assert legacy_events == 0


def test_signal_review_replay_does_not_repeat_transition_or_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    args = dict(
        signal_id="signal-1", target_state="IN_REVIEW", notes="Analyst opened review",
        idempotency_key="signal-review-key-0001",
    )
    first = review_discovery_signal(repo, principal(), **args)
    second = review_discovery_signal(repo, principal(), **args)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_signal_review_fails_closed_without_current_capability(tmp_path):
    repo = seeded_repository(tmp_path, grant=False)
    with pytest.raises(ReviewerAuthorizationError):
        review_discovery_signal(
            repo, principal(), signal_id="signal-1", target_state="IN_REVIEW",
            notes=None, idempotency_key="signal-review-key-0001",
        )
    with repo._connect() as connection:
        signal = connection.execute(
            "SELECT review_state FROM discovery_signals WHERE signal_id='signal-1'"
        ).fetchone()
        assert signal["review_state"] == "NEW"
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0


def test_signal_review_rejects_unknown_signal_without_audit(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(KeyError, match="Unknown discovery signal"):
        review_discovery_signal(
            repo, principal(), signal_id="missing", target_state="IN_REVIEW",
            notes=None, idempotency_key="signal-review-key-0001",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
