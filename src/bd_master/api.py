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
import sqlite3
import stat
from pathlib import Path
from urllib.parse import quote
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
)
from bd_master.auth.review_mutations import review_discovery_signal
from bd_master.auth.review_requests import (
    create_review_action_request,
    decide_review_action_request,
    list_pending_review_action_requests,
)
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
            self._require_fields(payload, {"decision", "notes"}, {"decision"})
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


def _validate_application_database_path(database_path: str) -> str:
    """Reject path aliases and non-regular SQLite files before opening production state."""
    path = Path(database_path)
    absolute = Path(os.path.abspath(path))
    if not path.is_absolute() or path != absolute:
        raise RuntimeError("BD_MASTER_DB_PATH must be a normalized absolute path")
    try:
        parent = path.parent
        if not parent.is_dir() or parent.resolve(strict=True) != parent:
            raise RuntimeError("BD_MASTER_DB_PATH parent must be an existing non-symlink directory")
        parent_metadata = os.stat(parent, follow_symlinks=False)
        if (not stat.S_ISDIR(parent_metadata.st_mode)
                or parent_metadata.st_uid != os.geteuid()
                or parent_metadata.st_mode & 0o022):
            raise RuntimeError("SQLite state directory must be service-owned and not group/world writable")
        try:
            database_metadata = os.lstat(path)
        except FileNotFoundError:
            raise RuntimeError("BD_MASTER_DB_PATH must point to an existing restored SQLite database") from None
        if (not stat.S_ISREG(database_metadata.st_mode) or database_metadata.st_nlink != 1
                or database_metadata.st_uid != os.geteuid()
                or database_metadata.st_mode & 0o077 or database_metadata.st_size < 1):
            raise RuntimeError("SQLite database must be a non-empty private service-owned regular file")
        for candidate in (
            Path(f"{path}-wal"), Path(f"{path}-shm"), Path(f"{path}-journal"),
        ):
            try:
                metadata = os.lstat(candidate)
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                    or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
                raise RuntimeError("SQLite sidecars must be private service-owned regular files")
        database_uri = f"file:{quote(str(path), safe='/')}?mode=ro"
        try:
            with sqlite3.connect(database_uri, uri=True) as connection:
                integrity = [row[0] for row in connection.execute("PRAGMA quick_check(1)")]
                foreign_key_violations = list(connection.execute("PRAGMA foreign_key_check"))
                tables = {
                    row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
        except sqlite3.DatabaseError:
            raise RuntimeError("BD_MASTER_DB_PATH is not a readable SQLite database") from None
        if (integrity != ["ok"] or foreign_key_violations
                or not {"companies", "evidence"}.issubset(tables)):
            raise RuntimeError("BD_MASTER_DB_PATH is not an intact BD Master state database")
    except OSError:
        raise RuntimeError("BD_MASTER_DB_PATH could not be safely inspected") from None
    return str(path)


def create_app(environ=None):
    env = os.environ if environ is None else environ
    database_path = env.get("BD_MASTER_DB_PATH", "").strip()
    if not database_path:
        raise RuntimeError("BD_MASTER_DB_PATH must identify the protected application database")
    if env.get("BD_REVIEW_API_ENABLED", "").strip().lower() != "true":
        raise RuntimeError("BD_REVIEW_API_ENABLED=true is required to activate reviewer routes")
    database_path = _validate_application_database_path(database_path)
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
