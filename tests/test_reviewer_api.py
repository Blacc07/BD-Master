import io
import json

import pytest

from bd_master.api import ReviewerAPI, create_app
from bd_master.auth.entra import ReviewerAuthenticationError, ReviewerPrincipal


class FakeAuthenticator:
    def authenticate(self, token):
        if token != "valid":
            raise ReviewerAuthenticationError("invalid")
        return ReviewerPrincipal(
            issuer="https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0",
            subject="reviewer-1",
            tenant_id="11111111-2222-3333-4444-555555555555",
            client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            token_roles=frozenset({"Reviewer"}),
            auth_contexts=frozenset({"c1"}),
        )


def invoke(app, *, method="POST", path="/v1/reviews/signals/signal-1",
           token="valid", body=b'{"target_state":"IN_REVIEW","notes":"check"}',
           idempotency="request-key-0001", content_length=None):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "HTTP_IDEMPOTENCY_KEY": idempotency,
        "CONTENT_TYPE": "application/json",
        "CONTENT_LENGTH": str(len(body)) if content_length is None else content_length,
        "wsgi.input": io.BytesIO(body),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    response = b"".join(app(environ, start_response))
    return captured, json.loads(response)


def test_health_is_read_only_and_does_not_require_bearer(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, method="GET", path="/health", token=None, body=b"")
    assert result["status"] == "200 OK"
    assert body == {"status": "ok"}


def test_mutation_requires_bearer_authentication(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, token=None)
    assert result["status"] == "401 Unauthorized"
    assert body == {"error": "authentication_required"}


def test_invalid_token_is_rejected_without_details(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, token="not-valid")
    assert result["status"] == "401 Unauthorized"
    assert body == {"error": "invalid_token"}


def test_mutation_requires_idempotency_key(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, idempotency="bad")
    assert result["status"] == "400 Bad Request"
    assert body == {"error": "invalid_request"}


def test_duplicate_json_keys_are_rejected(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, body=b'{"target_state":"NEW","target_state":"DISMISSED"}')
    assert result["status"] == "400 Bad Request"
    assert body == {"error": "invalid_request"}


def test_unsupported_routes_do_not_fall_through(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, path="/v1/unknown")
    assert result["status"] == "404 Not Found"
    assert body == {"error": "not_found"}


def test_create_app_requires_explicit_database_path():
    with pytest.raises(RuntimeError, match="BD_MASTER_DB_PATH"):
        create_app({})

def test_mutations_reject_non_json_content_type(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-content-type.sqlite3"), FakeAuthenticator())
    environ = {
        "REQUEST_METHOD": "POST", "PATH_INFO": "/v1/reviews/signals/signal-1",
        "HTTP_AUTHORIZATION": "Bearer valid", "HTTP_IDEMPOTENCY_KEY": "request-key-0001",
        "CONTENT_TYPE": "text/plain", "CONTENT_LENGTH": "2", "wsgi.input": io.BytesIO(b"{}"),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
    body = b"".join(app(environ, start_response))
    assert captured["status"] == "415 Unsupported Media Type"
    assert json.loads(body) == {"error": "json_required"}


def test_signal_review_route_calls_protected_service_with_verified_principal(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_review(repository, principal, **kwargs):
        seen["subject"] = principal.subject
        seen["kwargs"] = kwargs
        return {"replayed": False, "response": {"signal_id": kwargs["signal_id"]}}
    monkeypatch.setattr(api_module, "review_discovery_signal", fake_review)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-route.sqlite3"), FakeAuthenticator())
    result, body = invoke(app)
    assert result["status"] == "200 OK"
    assert body["response"]["signal_id"] == "signal-1"
    assert seen["subject"] == "reviewer-1"
    assert seen["kwargs"]["idempotency_key"] == "request-key-0001"

def test_review_request_route_persists_maker_payload_under_verified_identity(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_create(repository, maker, **kwargs):
        seen["maker"] = maker.subject
        seen["operation"] = kwargs["operation"]
        seen["payload"] = kwargs["payload"]
        return {"replayed": False, "response": {"request_id": "11111111-2222-3333-4444-555555555555", "status": "PENDING"}}
    monkeypatch.setattr(api_module, "create_review_action_request", fake_create)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-review-request.sqlite3"), FakeAuthenticator())
    body = json.dumps({
        "operation": "signal.promote",
        "payload": {
            "signal_id": "signal-1", "company_name": "Example",
            "website": "https://example.com",
            "first_party_evidence_url": "https://example.com/about",
            "first_party_evidence_excerpt": "Exact official statement",
        },
        "notes": "Request independent approval",
    }).encode()
    result, response = invoke(app, path="/v1/review-requests", body=body)
    assert result["status"] == "200 OK"
    assert response["response"]["status"] == "PENDING"
    assert seen["maker"] == "reviewer-1"
    assert seen["operation"] == "signal.promote"
    assert seen["payload"]["signal_id"] == "signal-1"


def test_review_decision_route_dispatches_persisted_request(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_decide(repository, checker, **kwargs):
        seen["checker"] = checker.subject
        seen["request_id"] = kwargs["request_id"]
        seen["confirmations"] = kwargs["confirmations"]
        return {"replayed": False, "response": {"status": "APPROVED"}}
    monkeypatch.setattr(api_module, "decide_review_action_request", fake_decide)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-review-decision.sqlite3"), FakeAuthenticator())
    result, response = invoke(
        app, path="/v1/review-requests/11111111-2222-3333-4444-555555555555/decision",
        body=b'{"decision":"APPROVE","notes":"Independent check","confirmations":{"source_identity_confirmed":true,"claim_attribution_confirmed":true}}',
    )
    assert result["status"] == "200 OK"
    assert response["response"]["status"] == "APPROVED"
    assert seen["checker"] == "reviewer-1"
    assert seen["request_id"] == "11111111-2222-3333-4444-555555555555"
    assert seen["confirmations"] == {
        "source_identity_confirmed": True,
        "claim_attribution_confirmed": True,
    }


def test_request_body_over_limit_is_rejected(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-size.sqlite3"), FakeAuthenticator())
    body = b"x" * 65_537
    result, response = invoke(app, body=body)
    assert result["status"] == "400 Bad Request"
    assert response == {"error": "invalid_request"}

def test_create_app_requires_explicit_activation(tmp_path):
    with pytest.raises(RuntimeError, match="BD_REVIEW_API_ENABLED"):
        create_app({"BD_MASTER_DB_PATH": str(tmp_path / "disabled.sqlite3")})

def test_maker_checker_cannot_supply_maker_identity_to_direct_mutation_route(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-no-forged-maker.sqlite3"), FakeAuthenticator())
    result, body = invoke(
        app, path="/v1/reviews/signals/signal-1/promote",
        body=b'{"maker_subject":"other-reviewer"}',
    )
    assert result["status"] == "404 Not Found"
    assert body == {"error": "not_found"}


def test_review_request_api_rejects_unknown_outer_fields(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-strict-fields.sqlite3"), FakeAuthenticator())
    body = b'{"operation":"signal.promote","payload":{},"maker_subject":"forged"}'
    result, response = invoke(app, path="/v1/review-requests", body=body)
    assert result["status"] == "400 Bad Request"
    assert response == {"error": "invalid_request"}

def test_pending_review_queue_route_requires_verified_principal(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_list(repository, reviewer):
        seen["subject"] = reviewer.subject
        return {"requests": [], "count": 0, "limit": 50}
    monkeypatch.setattr(api_module, "list_pending_review_action_requests", fake_list)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-queue.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, method="GET", path="/v1/review-requests", body=b"")
    assert result["status"] == "200 OK"
    assert body["count"] == 0
    assert seen["subject"] == "reviewer-1"

def test_admin_request_queue_route_requires_verified_principal(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_list(repository, reviewer):
        seen["subject"] = reviewer.subject
        return {"requests": [], "count": 0, "limit": 50}
    monkeypatch.setattr(api_module, "list_pending_reviewer_admin_requests", fake_list)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-admin-queue.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, method="GET", path="/v1/reviewer-admin/requests", body=b"")
    assert result["status"] == "200 OK"
    assert body["count"] == 0
    assert seen["subject"] == "reviewer-1"

@pytest.mark.parametrize("number", [b"NaN", b"Infinity", b"1e9999"])
def test_non_finite_json_numbers_are_rejected(tmp_path, number):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-nan.sqlite3"), FakeAuthenticator())
    body = b'{"target_state":"IN_REVIEW","notes":' + number + b'}'
    result, response = invoke(app, body=body)
    assert result["status"] == "400 Bad Request"
    assert response == {"error": "invalid_request"}

def test_api_checker_approval_uses_persisted_maker_and_commits_review_atomically(tmp_path):
    from datetime import datetime, timezone
    from bd_master.auth.entra import ReviewerPrincipal
    from bd_master.auth.review_requests import create_review_action_request
    from bd_master.database.repository import SQLiteRepository

    repository = SQLiteRepository(tmp_path / "api-full-review.sqlite3")
    issuer = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
    tenant = "11111111-2222-3333-4444-555555555555"
    now = datetime.now(timezone.utc).isoformat()
    with repository._connect() as connection:
        for subject in ("maker-1", "reviewer-1"):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (issuer, subject, tenant, now, now),
            )
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (issuer, subject, "companies:promote", now, "bootstrap"),
            )
        connection.execute(
            """INSERT INTO discovery_signals(
                   signal_id,pipeline,source_name,feed_url,article_url,title,
                   summary,observed_at,review_state
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("signal-1", "market_making_hft", "feed", "https://feed.example/rss",
             "https://publisher.example/story", "Example story", "", now, "IN_REVIEW"),
        )
    maker = ReviewerPrincipal(
        issuer=issuer, subject="maker-1", tenant_id=tenant,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )
    created = create_review_action_request(
        repository, maker, operation="signal.promote",
        payload={
            "signal_id": "signal-1", "company_name": "Example Markets",
            "website": "https://example.com",
            "first_party_evidence_url": "https://example.com/about",
            "first_party_evidence_excerpt": "Official company identity statement.",
        },
        notes="Maker's evidence-backed promotion proposal.",
        idempotency_key="api-maker-request-0001",
    )
    request_id = created["response"]["request_id"]
    app = ReviewerAPI(repository, FakeAuthenticator())
    result, body = invoke(
        app, path=f"/v1/review-requests/{request_id}/decision",
        body=b'{"decision":"APPROVE","notes":"Checker independently reviewed the promotion evidence and request."}',
        idempotency="api-checker-decision-0001",
    )
    assert result["status"] == "200 OK"
    assert body["response"]["status"] == "REVIEW_REQUIRED"
    with repository._connect() as connection:
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        signal = connection.execute(
            "SELECT review_state,reviewed_by,company_id FROM discovery_signals WHERE signal_id='signal-1'"
        ).fetchone()
        assert request_row["status"] == "APPROVED"
        assert request_row["decided_by_subject"] == "reviewer-1"
        assert signal["review_state"] == "PROMOTED_TO_COMPANY"
        assert signal["reviewed_by"] == "reviewer-1"
        assert signal["company_id"] is not None
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 2


def test_api_accepts_hft_corroboration_as_a_closed_maker_request_operation(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository
    seen = {}
    def fake_create(repository, maker, **kwargs):
        seen["subject"] = maker.subject
        seen.update(kwargs)
        return {"replayed": False, "response": {"request_id": "request-1", "status": "PENDING"}}
    monkeypatch.setattr(api_module, "create_review_action_request", fake_create)
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-hft-request.sqlite3"), FakeAuthenticator())
    body = json.dumps({
        "operation": "hft_corroboration.review",
        "payload": {
            "company_id": "company-1", "corroboration_id": 7,
            "decision": "APPROVE_AS_EVIDENCE",
            "claim_category": "MARKET_MAKING",
            "metric_name": "liquidity_and_trading_activity",
            "metric_value": 84,
            "method": "Independent analyst rubric review.",
            "evidence_confidence": 0.88,
            "notes": "Publisher ownership and company attribution checked.",
        },
        "notes": "Maker requests review of the external corroboration.",
    }).encode()
    result, response = invoke(app, path="/v1/review-requests", body=body)
    assert result["status"] == "200 OK"
    assert response["response"]["status"] == "PENDING"
    assert seen["operation"] == "hft_corroboration.review"
    assert seen["subject"] == "reviewer-1"
    assert seen["idempotency_key"] == "request-key-0001"


def test_authentication_denial_emits_secret_safe_security_log(tmp_path, caplog):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-auth-log.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, token="sensitive-invalid-token")
    assert result["status"] == "401 Unauthorized"
    assert body == {"error": "invalid_token"}
    assert "reviewer_authentication_denied" in caplog.text
    assert "sensitive-invalid-token" not in caplog.text



@pytest.mark.parametrize("content_length", ["１２３", "999999999999999999", "-1", ""])
def test_api_rejects_non_ascii_or_unbounded_content_length(tmp_path, content_length):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-content-length.sqlite3"), FakeAuthenticator())
    result, response = invoke(app, content_length=content_length)
    assert result["status"] == "400 Bad Request"
    assert response == {"error": "invalid_request"}



@pytest.mark.parametrize("key", ["12345678", "123456789012345"])
def test_api_rejects_idempotency_keys_shorter_than_database_contract(tmp_path, key):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-short-idempotency.sqlite3"), FakeAuthenticator())
    result, body = invoke(app, idempotency=key)
    assert result["status"] == "400 Bad Request"
    assert body == {"error": "invalid_request"}



def test_create_app_rejects_symlinked_database_path(tmp_path):
    real_database = tmp_path / "real.sqlite3"
    real_database.write_bytes(b"")
    linked_database = tmp_path / "linked.sqlite3"
    linked_database.symlink_to(real_database)
    with pytest.raises(RuntimeError, match="SQLite (database|sidecars)"):
        create_app({
            "BD_MASTER_DB_PATH": str(linked_database),
            "BD_REVIEW_API_ENABLED": "true",
        })


def test_create_app_requires_normalized_absolute_database_path():
    with pytest.raises(RuntimeError, match="normalized absolute path"):
        create_app({
            "BD_MASTER_DB_PATH": "relative/bd_master.sqlite3",
            "BD_REVIEW_API_ENABLED": "true",
        })



def test_create_app_rejects_symlinked_sqlite_wal_sidecar(tmp_path):
    target = tmp_path / "sidecar-target"
    target.write_bytes(b"wal")
    database = tmp_path / "application.sqlite3"
    database.write_bytes(b"sqlite-placeholder")
    database.chmod(0o600)
    (tmp_path / "application.sqlite3-wal").symlink_to(target)
    with pytest.raises(RuntimeError, match="SQLite (database|sidecars)"):
        create_app({
            "BD_MASTER_DB_PATH": str(database),
            "BD_REVIEW_API_ENABLED": "true",
        })


def test_create_app_rejects_symlinked_database_parent(tmp_path):
    real_directory = tmp_path / "real-state"
    real_directory.mkdir()
    linked_directory = tmp_path / "linked-state"
    linked_directory.symlink_to(real_directory, target_is_directory=True)
    with pytest.raises(RuntimeError, match="non-symlink directory"):
        create_app({
            "BD_MASTER_DB_PATH": str(linked_directory / "application.sqlite3"),
            "BD_REVIEW_API_ENABLED": "true",
        })



def test_create_app_rejects_hard_linked_database_path(tmp_path):
    original = tmp_path / "original.sqlite3"
    original.write_bytes(b"sqlite-placeholder")
    alias = tmp_path / "alias.sqlite3"
    try:
        alias.hardlink_to(original)
    except OSError:
        pytest.skip("hard links are unavailable on this filesystem")
    with pytest.raises(RuntimeError, match="SQLite (database|sidecars)"):
        create_app({
            "BD_MASTER_DB_PATH": str(alias),
            "BD_REVIEW_API_ENABLED": "true",
        })



def test_create_app_rejects_group_or_world_writable_database_directory(tmp_path):
    state_directory = tmp_path / "shared-state"
    state_directory.mkdir()
    state_directory.chmod(0o777)
    with pytest.raises(RuntimeError, match="service-owned and not group/world writable"):
        create_app({
            "BD_MASTER_DB_PATH": str(state_directory / "application.sqlite3"),
            "BD_REVIEW_API_ENABLED": "true",
        })



def test_create_app_refuses_to_create_an_empty_production_database(tmp_path):
    missing_database = tmp_path / "missing-restored.sqlite3"
    with pytest.raises(RuntimeError, match="existing restored SQLite database"):
        create_app({
            "BD_MASTER_DB_PATH": str(missing_database),
            "BD_REVIEW_API_ENABLED": "true",
        })
    assert not missing_database.exists()



def test_create_app_accepts_existing_private_restored_database(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    database = tmp_path / "restored.sqlite3"
    SQLiteRepository(database)
    database.chmod(0o600)
    app = create_app({
        "BD_MASTER_DB_PATH": str(database),
        "BD_REVIEW_API_ENABLED": "true",
        "BD_REVIEW_ENTRA_TENANT_ID": "11111111-2222-3333-4444-555555555555",
        "BD_REVIEW_ENTRA_AUDIENCE": "api://bd-master-review",
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
        "BD_REVIEW_ENTRA_REQUIRED_APP_ROLE": "Reviewer",
    })
    assert isinstance(app, ReviewerAPI)



def test_create_app_rejects_valid_but_empty_sqlite_file(tmp_path):
    import sqlite3

    database = tmp_path / "empty.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE placeholder(id INTEGER)")
    database.chmod(0o600)
    with pytest.raises(RuntimeError, match="intact BD Master state database"):
        create_app({
            "BD_MASTER_DB_PATH": str(database),
            "BD_REVIEW_API_ENABLED": "true",
        })


def test_create_app_rejects_non_sqlite_database_file(tmp_path):
    database = tmp_path / "not-sqlite.sqlite3"
    database.write_bytes(b"not a sqlite database")
    database.chmod(0o600)
    with pytest.raises(RuntimeError, match="not a readable SQLite database"):
        create_app({
            "BD_MASTER_DB_PATH": str(database),
            "BD_REVIEW_API_ENABLED": "true",
        })



def test_reviewer_admin_decision_api_requires_checker_notes(tmp_path, monkeypatch):
    import bd_master.api as api_module
    from bd_master.database.repository import SQLiteRepository

    called = []
    monkeypatch.setattr(
        api_module, "decide_reviewer_admin_request",
        lambda *args, **kwargs: called.append(True),
    )
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-admin-notes.sqlite3"), FakeAuthenticator())
    result, body = invoke(
        app,
        path="/v1/reviewer-admin/requests/11111111-2222-3333-4444-555555555555/decision",
        body=b'{"decision":"APPROVE"}',
    )
    assert result["status"] == "400 Bad Request"
    assert body == {"error": "invalid_request"}
    assert called == []



def _seed_api_reviewer(repo, capabilities):
    from datetime import datetime, timezone

    issuer = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
    subject = "reviewer-1"
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (issuer, subject, "11111111-2222-3333-4444-555555555555", 1, now, now),
        )
        for capability in capabilities:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (issuer, subject, capability, now, "security-admin"),
            )


def test_first_party_verification_queue_requires_live_evidence_capability(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repo = SQLiteRepository(tmp_path / "first-party-api-denied.sqlite3")
    _seed_api_reviewer(repo, {"review:signals"})
    app = ReviewerAPI(repo, FakeAuthenticator())
    result, body = invoke(
        app, method="GET",
        path="/v1/companies/company-1/first-party-verifications", body=b"",
    )
    assert result["status"] == "403 Forbidden"
    assert body == {"error": "forbidden"}


def test_first_party_verification_queue_is_company_scoped_and_authenticated(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repo = SQLiteRepository(tmp_path / "first-party-api-queue.sqlite3")
    _seed_api_reviewer(repo, {"evidence:review"})
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO companies(company_id,name,website,created_at)
               VALUES(?,?,?,?)""",
            ("company-1", "Example Market Makers", "https://example.com",
             "2026-12-27T00:00:00+00:00"),
        )
    app = ReviewerAPI(repo, FakeAuthenticator())
    result, body = invoke(
        app, method="GET",
        path="/v1/companies/company-1/first-party-verifications", body=b"",
    )
    assert result["status"] == "200 OK"
    assert result["headers"]["Cache-Control"] == "no-store"
    assert result["headers"]["X-Content-Type-Options"] == "nosniff"
    assert body == {"assessments": []}



def test_first_party_verification_queue_limit_is_bounded(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repo = SQLiteRepository(tmp_path / "first-party-limit.sqlite3")
    with pytest.raises(ValueError, match="page size"):
        repo.list_first_party_verifications("company-1", limit=101)
    with pytest.raises(ValueError, match="page size"):
        repo.list_first_party_verifications("company-1", limit=True)



@pytest.mark.parametrize("body", [
    b'{"target_state":"IN_REVIEW","notes":"\\ud800"}',
    b'{"\\udfff":"value","target_state":"IN_REVIEW"}',
])
def test_unpaired_unicode_surrogates_are_rejected_as_bad_requests(tmp_path, body):
    from bd_master.database.repository import SQLiteRepository
    app = ReviewerAPI(SQLiteRepository(tmp_path / "api-surrogate.sqlite3"), FakeAuthenticator())
    result, response = invoke(app, body=body)
    assert result["status"] == "400 Bad Request"
    assert response == {"error": "invalid_request"}



def _seed_first_party_read_access(repository, *, enabled=True, grant=True):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    principal = FakeAuthenticator().authenticate("valid")
    with repository._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (principal.issuer, principal.subject, principal.tenant_id,
             int(enabled), now, now),
        )
        if grant:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (principal.issuer, principal.subject, "evidence:review", now, "security-admin"),
            )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-read-1", "Example", "https://example.com", now),
        )
        assessment = {
            "status": "SOURCE_AND_IDENTITY_VERIFIED",
            "company_id": "company-read-1",
            "pipeline": "market_making_hft",
            "source_url": "https://example.com/about",
            "qualification_usable": False,
            "commercial_metrics": {},
            "verified_claims": [],
        }
        connection.execute(
            """INSERT INTO first_party_verification_assessments(
                   company_id,pipeline,source_url,retrieved_at,assessment_status,
                   verified_claim_count,assessment_json,created_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            ("company-read-1", "market_making_hft", "https://example.com/about",
             now, "SOURCE_AND_IDENTITY_VERIFIED", 0, json.dumps(assessment), now),
        )


def test_first_party_assessment_read_requires_live_evidence_capability(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    repository = SQLiteRepository(tmp_path / "first-party-read-denied.sqlite3")
    _seed_first_party_read_access(repository, grant=False)
    app = ReviewerAPI(repository, FakeAuthenticator())
    result, body = invoke(
        app, method="GET",
        path="/v1/companies/company-read-1/first-party-verifications",
        body=b"",
    )
    assert result["status"] == "403 Forbidden"
    assert body == {"error": "forbidden"}


def test_first_party_assessment_read_returns_authorized_records(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    repository = SQLiteRepository(tmp_path / "first-party-read-allowed.sqlite3")
    _seed_first_party_read_access(repository)
    repository.get_reviewer_authorization = lambda _principal_id: pytest.fail(
        "assessment read must use the same connection for authorization and data access"
    )
    app = ReviewerAPI(repository, FakeAuthenticator())
    result, body = invoke(
        app, method="GET",
        path="/v1/companies/company-read-1/first-party-verifications",
        body=b"",
    )
    assert result["status"] == "200 OK"
    assert len(body["assessments"]) == 1
    assert body["assessments"][0]["company_id"] == "company-read-1"
    assert body["assessments"][0]["qualification_usable"] is False



def test_first_party_assessment_read_rejects_disabled_reviewer(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    repository = SQLiteRepository(tmp_path / "first-party-read-disabled.sqlite3")
    _seed_first_party_read_access(repository, enabled=False)
    app = ReviewerAPI(repository, FakeAuthenticator())
    result, body = invoke(
        app, method="GET",
        path="/v1/companies/company-read-1/first-party-verifications",
        body=b"",
    )
    assert result["status"] == "403 Forbidden"
    assert body == {"error": "forbidden"}
