from datetime import datetime, timezone
import json

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_mutations import promote_discovery_signal
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
CHECKER = "checker-subject"
MAKER = "maker-subject"


def principal(subject=CHECKER):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path, *, maker_grant=True, checker_grant=True):
    repo = SQLiteRepository(tmp_path / "signal-promotion.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject, granted in ((CHECKER, checker_grant), (MAKER, maker_grant)):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (ISSUER, subject, TENANT, now, now),
            )
            if granted:
                connection.execute(
                    """INSERT INTO reviewer_capabilities(
                           issuer,subject,capability,granted_at,granted_by
                       ) VALUES(?,?,?,?,?)""",
                    (ISSUER, subject, "companies:promote", now, "security-admin"),
                )
        connection.execute(
            """INSERT INTO discovery_signals(
                   signal_id,pipeline,source_name,feed_url,article_url,title,
                   summary,observed_at,review_state
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("signal-1", "market_making_hft", "feed", "https://feed.example/rss",
             "https://publisher.example/story", "Example story", "",
             now, "IN_REVIEW"),
        )
    return repo


def promote(repo, *, maker=(ISSUER, MAKER), key="signal-promotion-key-0001",
            website="https://example.com", evidence_url="https://example.com/about"):
    return promote_discovery_signal(
        repo, principal(), maker_principal_id=maker,
        signal_id="signal-1", company_name="Example Markets",
        website=website,
        first_party_evidence_url=evidence_url,
        first_party_evidence_excerpt="The official company page identifies Example Markets.",
        country="NG", checker_notes="Checker independently verified company identity and official-domain evidence.",
        idempotency_key=key,
    )


def test_signal_promotion_requires_distinct_enabled_maker_and_checker(tmp_path):
    repo = seeded_repository(tmp_path)
    result = promote(repo)
    assert result["replayed"] is False
    company_id = result["response"]["company_id"]
    with repo._connect() as connection:
        company = connection.execute(
            "SELECT name,website,country FROM companies WHERE company_id=?", (company_id,)
        ).fetchone()
        signal = connection.execute(
            "SELECT review_state,company_id,reviewed_by,review_notes FROM discovery_signals WHERE signal_id='signal-1'"
        ).fetchone()
        evidence = connection.execute(
            "SELECT claim FROM evidence WHERE company_id=?", (company_id,)
        ).fetchone()
        opportunity = connection.execute(
            "SELECT status FROM opportunities WHERE company_id=?", (company_id,)
        ).fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
    assert company["name"] == "Example Markets"
    assert company["country"] == "NG"
    assert signal["review_state"] == "PROMOTED_TO_COMPANY"
    assert signal["company_id"] == company_id
    assert signal["reviewed_by"] == CHECKER
    assert signal["review_notes"] == "Checker independently verified company identity and official-domain evidence."
    assert evidence["claim"] == "company_identity_and_first_party_presence"
    assert opportunity["status"] == "REVIEW_REQUIRED"
    assert event["actor_subject"] == CHECKER
    assert event["entity_id"] == "signal-1"
    assert json.loads(event["payload_json"])["details"]["checker_notes"] == signal["review_notes"]


def test_signal_promotion_replay_returns_original_company_without_duplicate_rows(tmp_path):
    repo = seeded_repository(tmp_path)
    first = promote(repo)
    second = promote(repo)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM evidence").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_signal_promotion_rejects_self_approval(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        promote(repo, maker=(ISSUER, CHECKER))
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0


def test_signal_promotion_requires_maker_and_checker_capabilities(tmp_path):
    repo = seeded_repository(tmp_path, maker_grant=False)
    with pytest.raises(ReviewerAuthorizationError):
        promote(repo)
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0



@pytest.mark.parametrize("field,url", [
    ("website", "https://example.com/?%61ccess_token=secret-value"),
    ("evidence_url", "https://example.com/about?X-Amz-Signature=secret-value"),
    ("website", "https://example.com\\\\@evil.example"),
    ("evidence_url", "https://example.com/about/%0d%0aheader"),
])
def test_signal_promotion_rejects_credential_bearing_or_ambiguous_urls(tmp_path, field, url):
    repo = seeded_repository(tmp_path)
    kwargs = {field: url}
    with pytest.raises(ValueError):
        promote(repo, **kwargs)
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
