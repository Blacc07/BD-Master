"""Minimal WSGI API for authenticated reviewer mutations.

Run behind a TLS-terminating reverse proxy. The built-in development server
binds to loopback by default and is not a production TLS server.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from wsgiref.simple_server import make_server

from bd_master.auth.admin_requests import (
    create_reviewer_admin_request,
    decide_reviewer_admin_request,
    list_pending_reviewer_admin_requests,
)
from bd_master.auth.entra import (
    EntraReviewerAuthenticator,
    EntraReviewerConfig,
    ReviewerAuthenticationError,
    ReviewerAuthorizationError,
    authorize_reviewer,
)
from bd_master.auth.review_mutations import review_discovery_signal
from bd_master.auth.review_requests import (
    create_review_action_request,
    decide_review_action_request,
    list_pending_review_action_requests,
)
from bd_master.database.paths import validate_protected_database_path
from bd_master.database.repository import IdempotencyConflictError, SQLiteRepository


_LOG = logging.getLogger("bd_master.reviewer_api")
_MAX_BODY_BYTES = 65_536
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{16,128}$")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON object contains a duplicate key")
        result[key] = value
    return result


def _reject_non_finite(value):
    raise ValueError("Non-finite JSON numbers are not accepted")


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("Non-finite JSON numbers are not accepted")
    return parsed


def _reject_unpaired_surrogates(value) -> None:
    """Reject lone UTF-16 surrogate code points before JSON is persisted or echoed."""
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, str):
            if any(0xD800 <= ord(character) <= 0xDFFF for character in current):
                raise ValueError("JSON strings must contain valid Unicode scalar values")
        elif isinstance(current, dict):
            pending.extend(current.keys())
            pending.extend(current.values())
        elif isinstance(current, list):
            pending.extend(current)


def _json_object(raw: bytes) -> dict:
    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object,
            parse_constant=_reject_non_finite, parse_float=_finite_float,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Request body must be valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object")
    _reject_unpaired_surrogates(value)
    return value


def _list_first_party_verifications_authorized(repository, principal, company_id: str) -> dict:
    """Authorize and read reviewer-visible assessments in one SQLite snapshot."""
    with repository._connect() as connection:
        connection.execute("BEGIN")

        def lookup(principal_id):
            if (not isinstance(principal_id, tuple) or len(principal_id) != 2
                    or any(not isinstance(value, str) or not value.strip()
                           for value in principal_id)):
                return None
            row = connection.execute(
                """SELECT issuer,subject,tenant_id,enabled,updated_at
                   FROM reviewer_principals WHERE issuer=? AND subject=?""",
                principal_id,
            ).fetchone()
            if row is None:
                return None
            capabilities = connection.execute(
                """SELECT capability FROM reviewer_capabilities
                   WHERE issuer=? AND subject=? ORDER BY capability""",
                principal_id,
            ).fetchall()
            return {
                "issuer": row["issuer"], "subject": row["subject"],
                "tenant_id": row["tenant_id"], "enabled": row["enabled"] == 1,
                "capabilities": frozenset(item["capability"] for item in capabilities),
                "updated_at": row["updated_at"],
            }

        authorize_reviewer(principal, "evidence:review", lookup)
        rows = connection.execute(
            """SELECT a.assessment_id,a.company_id,a.pipeline,a.source_url,a.retrieved_at,
                      a.assessment_status,a.verified_claim_count,a.assessment_json,
                      a.review_status,a.qualification_usable,a.created_at,
                      r.review_id,r.decision AS review_decision,r.evidence_count,
                      r.reviewer,r.reviewed_at,r.notes AS review_notes
               FROM first_party_verification_assessments a
               LEFT JOIN first_party_verification_reviews r ON r.assessment_id=a.assessment_id
               WHERE a.company_id=? ORDER BY a.assessment_id LIMIT 50""",
            (company_id,),
        ).fetchall()
    assessments = []
    for row in rows:
        item = dict(row)
        item["qualification_usable"] = bool(item["qualification_usable"])
        item["assessment"] = json.loads(item.pop("assessment_json"))
        assessments.append(item)
    return {"assessments": assessments}


class ReviewerAPI:
    """Authenticated, bounded, fail-closed reviewer mutation API."""

    def __init__(self, repository: SQLiteRepository, authenticator: EntraReviewerAuthenticator):
        self.repository = repository
        self.authenticator = authenticator

    @staticmethod
    def _response(start_response, status: str, payload: dict):
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        start_response(status, [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
        ])
        return [body]

    @staticmethod
    def _require_fields(payload: dict, allowed: set[str], required: set[str] | None = None) -> None:
        if not set(payload).issubset(allowed) or not (required or set()).issubset(payload):
            raise ValueError("Request body has missing or unsupported fields")

    @staticmethod
    def _idempotency(environ) -> str:
        value = environ.get("HTTP_IDEMPOTENCY_KEY", "")
        if not isinstance(value, str) or not _IDEMPOTENCY_KEY.fullmatch(value):
            raise ValueError("A valid Idempotency-Key header (16-128 characters) is required")
        return value

    def _dispatch(self, path: str, payload: dict, principal, key: str):
        match = re.fullmatch(r"/v1/reviews/signals/([^/]+)", path)
        if match:
            self._require_fields(payload, {"target_state", "notes"}, {"target_state"})
            return review_discovery_signal(
                self.repository, principal, signal_id=match.group(1),
                target_state=payload.get("target_state"), notes=payload.get("notes"),
                idempotency_key=key,
            )

        if path == "/v1/review-requests":
            self._require_fields(payload, {"operation", "payload", "notes"}, {"operation", "payload"})
            return create_review_action_request(
                self.repository, principal,
                operation=payload.get("operation"),
                payload=payload.get("payload"),
                notes=payload.get("notes", ""),
                idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/review-requests/([0-9a-fA-F-]{36})/decision", path)
        if match:
            self._require_fields(payload, {"decision", "notes", "confirmations"}, {"decision"})
            return decide_review_action_request(
                self.repository, principal, request_id=match.group(1),
                decision=payload.get("decision"),
                idempotency_key=key, notes=payload.get("notes", ""),
                confirmations=payload.get("confirmations"),
            )

        if path == "/v1/reviewer-admin/requests":
            self._require_fields(payload, {"action", "target_subject", "capabilities", "notes"}, {"action", "target_subject"})
            return create_reviewer_admin_request(
                self.repository, principal, action=payload.get("action"),
                target_subject=payload.get("target_subject"),
                capabilities=payload.get("capabilities", []),
                notes=payload.get("notes", ""), idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/reviewer-admin/requests/([0-9a-fA-F-]{36})/decision", path)
        if match:
            self._require_fields(payload, {"decision", "notes"}, {"decision", "notes"})
            return decide_reviewer_admin_request(
                self.repository, principal, request_id=match.group(1),
                decision=payload.get("decision"), idempotency_key=key,
                notes=payload.get("notes", ""),
            )

        raise LookupError("Route not found")

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "")
        if method == "GET" and path == "/health":
            try:
                with self.repository._connect() as connection:
                    connection.execute("SELECT 1").fetchone()
            except Exception:
                return self._response(start_response, "503 Service Unavailable", {"status": "unavailable"})
            return self._response(start_response, "200 OK", {"status": "ok"})
        if method not in {"GET", "POST"}:
            return self._response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})

        authorization = environ.get("HTTP_AUTHORIZATION", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token or " " in token.strip():
            return self._response(start_response, "401 Unauthorized", {"error": "authentication_required"})
        try:
            principal = self.authenticator.authenticate(token.strip())
            if method == "GET":
                if path == "/v1/review-requests":
                    return self._response(
                        start_response, "200 OK",
                        list_pending_review_action_requests(self.repository, principal),
                    )
                match = re.fullmatch(r"/v1/companies/([^/]+)/first-party-verifications", path)
                if match:
                    return self._response(
                        start_response, "200 OK",
                        _list_first_party_verifications_authorized(
                            self.repository, principal, match.group(1),
                        ),
                    )
                if path == "/v1/reviewer-admin/requests":
                    return self._response(
                        start_response, "200 OK",
                        list_pending_reviewer_admin_requests(self.repository, principal),
                    )
                raise LookupError("Route not found")
            content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return self._response(start_response, "415 Unsupported Media Type", {"error": "json_required"})
            raw_length = environ.get("CONTENT_LENGTH", "")
            if not isinstance(raw_length, str) or not re.fullmatch(r"[0-9]{1,6}", raw_length):
                raise ValueError("A bounded decimal Content-Length is required")
            length = int(raw_length)
            if length < 1 or length > _MAX_BODY_BYTES:
                raise ValueError("Request body size is outside the permitted limit")
            stream = environ.get("wsgi.input")
            raw = stream.read(length) if stream is not None else b""
            if len(raw) != length:
                raise ValueError("Request body was truncated")
            payload = _json_object(raw)
            key = self._idempotency(environ)
            result = self._dispatch(path, payload, principal, key)
            return self._response(start_response, "200 OK", result)
        except ReviewerAuthenticationError:
            _LOG.warning("reviewer_authentication_denied method=%s", method)
            return self._response(start_response, "401 Unauthorized", {"error": "invalid_token"})
        except ReviewerAuthorizationError:
            _LOG.warning("reviewer_authorization_denied method=%s", method)
            return self._response(start_response, "403 Forbidden", {"error": "forbidden"})
        except LookupError:
            return self._response(start_response, "404 Not Found", {"error": "not_found"})
        except IdempotencyConflictError:
            _LOG.warning("reviewer_idempotency_conflict method=%s", method)
            return self._response(start_response, "409 Conflict", {"error": "idempotency_conflict"})
        except (ValueError, TypeError, KeyError):
            return self._response(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            # Log a bounded event code only; never log tokens, payloads, paths, or exception text.
            _LOG.error("reviewer_api_internal_error method=%s", method)
            return self._response(start_response, "500 Internal Server Error", {"error": "internal_error"})


def create_app(environ=None):
    env = os.environ if environ is None else environ
    database_path = env.get("BD_MASTER_DB_PATH", "").strip()
    if not database_path:
        raise RuntimeError("BD_MASTER_DB_PATH must identify the protected application database")
    if env.get("BD_REVIEW_API_ENABLED", "").strip().lower() != "true":
        raise RuntimeError("BD_REVIEW_API_ENABLED=true is required to activate reviewer routes")
    database_path = validate_protected_database_path(database_path)
    config = EntraReviewerConfig.from_env(env)
    return ReviewerAPI(SQLiteRepository(database_path), EntraReviewerAuthenticator(config))


def main():
    host = os.environ.get("BD_REVIEW_API_HOST", "127.0.0.1")
    port_text = os.environ.get("BD_REVIEW_API_PORT", "8765")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise SystemExit("BD_REVIEW_API_PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("BD_REVIEW_API_PORT must be between 1 and 65535")
    import ipaddress
    try:
        if not ipaddress.ip_address(host).is_loopback:
            raise SystemExit("The built-in WSGI server may bind only to a loopback address")
    except ValueError as exc:
        raise SystemExit("BD_REVIEW_API_HOST must be a numeric loopback address") from exc
    app = create_app()
    with make_server(host, port, app) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
