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
           idempotency="request-key-0001"):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "HTTP_IDEMPOTENCY_KEY": idempotency,
        "CONTENT_LENGTH": str(len(body)),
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
