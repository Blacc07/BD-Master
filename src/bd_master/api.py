"""Minimal WSGI API for authenticated reviewer mutations.

Run behind a TLS-terminating reverse proxy. The built-in development server
binds to loopback by default and is not a production TLS server.
"""
from __future__ import annotations

import json
import os
import re
from wsgiref.simple_server import make_server

from bd_master.auth.admin_requests import (
    create_reviewer_admin_request,
    decide_reviewer_admin_request,
)
from bd_master.auth.entra import (
    EntraReviewerAuthenticator,
    EntraReviewerConfig,
    ReviewerAuthenticationError,
    ReviewerAuthorizationError,
)
from bd_master.auth.review_mutations import (
    promote_discovery_signal,
    review_discovery_signal,
    review_first_party_verification,
    review_hft_independent_evidence,
    review_public_contact_candidate,
)
from bd_master.database.repository import IdempotencyConflictError, SQLiteRepository


_MAX_BODY_BYTES = 65_536
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON object contains a duplicate key")
        result[key] = value
    return result


def _json_object(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Request body must be valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object")
    return value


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
        ])
        return [body]

    @staticmethod
    def _maker(payload: dict, principal) -> tuple[str, str]:
        subject = payload.get("maker_subject")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("maker_subject is required for this operation")
        return principal.issuer, subject

    @staticmethod
    def _idempotency(environ) -> str:
        value = environ.get("HTTP_IDEMPOTENCY_KEY", "")
        if not isinstance(value, str) or not _IDEMPOTENCY_KEY.fullmatch(value):
            raise ValueError("A valid Idempotency-Key header (8-128 characters) is required")
        return value

    def _dispatch(self, path: str, payload: dict, principal, key: str):
        match = re.fullmatch(r"/v1/reviews/signals/([^/]+)", path)
        if match:
            return review_discovery_signal(
                self.repository, principal, signal_id=match.group(1),
                target_state=payload.get("target_state"), notes=payload.get("notes"),
                idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/reviews/signals/([^/]+)/promote", path)
        if match:
            return promote_discovery_signal(
                self.repository, principal,
                maker_principal_id=self._maker(payload, principal),
                signal_id=match.group(1), company_name=payload.get("company_name"),
                website=payload.get("website"),
                first_party_evidence_url=payload.get("first_party_evidence_url"),
                first_party_evidence_excerpt=payload.get("first_party_evidence_excerpt"),
                country=payload.get("country"), idempotency_key=key,
            )

        if path == "/v1/reviews/hft-independent-evidence":
            return review_hft_independent_evidence(
                self.repository, principal,
                maker_principal_id=self._maker(payload, principal),
                company_id=payload.get("company_id"), pipeline=payload.get("pipeline"),
                claim=payload.get("claim"), source_url=payload.get("source_url"),
                notes=payload.get("notes"), idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/reviews/public-contact-candidates/([0-9]+)", path)
        if match:
            return review_public_contact_candidate(
                self.repository, principal,
                maker_principal_id=self._maker(payload, principal),
                company_id=payload.get("company_id"), candidate_id=int(match.group(1)),
                decision=payload.get("decision"), notes=payload.get("notes"),
                idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/reviews/first-party-verifications/([0-9]+)", path)
        if match:
            return review_first_party_verification(
                self.repository, principal,
                maker_principal_id=self._maker(payload, principal),
                company_id=payload.get("company_id"), assessment_id=int(match.group(1)),
                decision=payload.get("decision"),
                source_identity_confirmed=payload.get("source_identity_confirmed", False),
                claim_attribution_confirmed=payload.get("claim_attribution_confirmed", False),
                notes=payload.get("notes", ""), idempotency_key=key,
            )

        if path == "/v1/reviewer-admin/requests":
            return create_reviewer_admin_request(
                self.repository, principal, action=payload.get("action"),
                target_subject=payload.get("target_subject"),
                capabilities=payload.get("capabilities", []),
                notes=payload.get("notes", ""), idempotency_key=key,
            )

        match = re.fullmatch(r"/v1/reviewer-admin/requests/([0-9a-fA-F-]{36})/decision", path)
        if match:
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
        if method != "POST":
            return self._response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})

        authorization = environ.get("HTTP_AUTHORIZATION", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token or " " in token.strip():
            return self._response(start_response, "401 Unauthorized", {"error": "authentication_required"})
        try:
            content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return self._response(start_response, "415 Unsupported Media Type", {"error": "json_required"})
            principal = self.authenticator.authenticate(token.strip())
            raw_length = environ.get("CONTENT_LENGTH", "")
            if not raw_length.isdigit():
                raise ValueError("Content-Length is required")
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
            return self._response(start_response, "401 Unauthorized", {"error": "invalid_token"})
        except ReviewerAuthorizationError:
            return self._response(start_response, "403 Forbidden", {"error": "forbidden"})
        except LookupError:
            return self._response(start_response, "404 Not Found", {"error": "not_found"})
        except IdempotencyConflictError:
            return self._response(start_response, "409 Conflict", {"error": "idempotency_conflict"})
        except (ValueError, TypeError, KeyError):
            return self._response(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            # No exception text, database path, token, or provider detail is returned.
            return self._response(start_response, "500 Internal Server Error", {"error": "internal_error"})


def create_app(environ=None):
    env = os.environ if environ is None else environ
    database_path = env.get("BD_MASTER_DB_PATH", "").strip()
    if not database_path:
        raise RuntimeError("BD_MASTER_DB_PATH must identify the protected application database")
    if env.get("BD_REVIEW_API_ENABLED", "").strip().lower() != "true":
        raise RuntimeError("BD_REVIEW_API_ENABLED=true is required to activate reviewer routes")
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
