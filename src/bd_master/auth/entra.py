"""Fail-closed Microsoft Entra ID access-token verification for reviewer services.

This module authenticates an API access token. It deliberately does not expose
HTTP routes or perform database writes. Callers must separately authorize the
stable (issuer, subject) principal against current server-side assignments.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Any

import jwt


_GUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_MAX_TOKEN_LENGTH = 32_768
_CLOCK_SKEW_SECONDS = 60
_MAX_TOKEN_AGE_SECONDS = 90 * 60


class ReviewerAuthenticationError(ValueError):
    """A reviewer token or its required configuration is invalid."""


class ReviewerAuthorizationError(PermissionError):
    """The authenticated principal lacks a current server-side capability."""


@dataclass(frozen=True)
class EntraReviewerConfig:
    tenant_id: str
    audience: str
    allowed_client_ids: frozenset[str]
    required_auth_context: str
    required_app_role: str
    jwks_url: str
    issuer: str

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "EntraReviewerConfig":
        env = os.environ if environ is None else environ
        tenant = env.get("BD_REVIEW_ENTRA_TENANT_ID", "").strip()
        audience = env.get("BD_REVIEW_ENTRA_AUDIENCE", "").strip()
        clients = frozenset(
            item.strip().lower() for item in env.get("BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS", "").split(",")
            if item.strip()
        )
        auth_context = env.get("BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT", "").strip()
        app_role = env.get("BD_REVIEW_ENTRA_REQUIRED_APP_ROLE", "").strip()
        if not _GUID.fullmatch(tenant):
            raise ReviewerAuthenticationError("A valid single-tenant Entra tenant ID is required")
        tenant = tenant.lower()
        if not audience:
            raise ReviewerAuthenticationError("The reviewer API audience is required")
        if not clients or any(not _GUID.fullmatch(item) for item in clients):
            raise ReviewerAuthenticationError("Authorized client application IDs must be valid GUIDs")
        if not auth_context:
            raise ReviewerAuthenticationError("The required Entra authentication context is required")
        if not app_role:
            raise ReviewerAuthenticationError("The required Entra application role is required")
        normalized_tenant = tenant.lower()
        issuer = f"https://login.microsoftonline.com/{normalized_tenant}/v2.0"
        return cls(
            tenant_id=normalized_tenant,
            audience=audience,
            allowed_client_ids=clients,
            required_auth_context=auth_context,
            required_app_role=app_role,
            jwks_url=f"https://login.microsoftonline.com/{normalized_tenant}/discovery/v2.0/keys",
            issuer=issuer,
        )


@dataclass(frozen=True)
class ReviewerPrincipal:
    issuer: str
    subject: str
    tenant_id: str
    client_id: str
    token_roles: frozenset[str]
    auth_contexts: frozenset[str]
    token_fingerprint: str | None = None

    @property
    def principal_id(self) -> tuple[str, str]:
        """Stable identity; never substitute email, UPN, or display name."""
        return self.issuer, self.subject


class EntraReviewerAuthenticator:
    """Validate Entra v2 API tokens using PyJWT's maintained JWKS implementation."""

    def __init__(
        self,
        config: EntraReviewerConfig,
        *,
        jwks_client: Any | None = None,
    ) -> None:
        self.config = config
        self._jwks_client = jwks_client or jwt.PyJWKClient(
            config.jwks_url, cache_jwk_set=True, lifespan=300,
            timeout=5,
        )

    def authenticate(self, token: str) -> ReviewerPrincipal:
        if not isinstance(token, str) or not token or len(token) > _MAX_TOKEN_LENGTH:
            raise ReviewerAuthenticationError("A bounded bearer access token is required")
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=["RS256"],
                audience=self.config.audience,
                issuer=self.config.issuer,
                leeway=_CLOCK_SKEW_SECONDS,
                options={
                    "require": ["exp", "iat", "nbf", "iss", "sub", "tid", "roles", "acrs"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_nbf": True,
                    "verify_iss": True,
                    "verify_aud": True,
                },
            )
            header = jwt.get_unverified_header(token)
        except Exception as exc:
            # Do not propagate provider/JWT exceptions; they may contain token data.
            raise ReviewerAuthenticationError("Bearer token verification failed") from None

        if not isinstance(header, Mapping):
            raise ReviewerAuthenticationError("Unsupported access-token header")
        token_type = header.get("typ", "JWT")
        if (header.get("alg") != "RS256"
                or not isinstance(token_type, str) or token_type.upper() != "JWT"
                or "crit" in header or header.get("b64") is False):
            raise ReviewerAuthenticationError("Unsupported access-token header")
        if claims.get("ver") != "2.0":
            raise ReviewerAuthenticationError("Only Entra v2 access tokens are accepted")
        issued_at = claims.get("iat")
        if (isinstance(issued_at, bool) or not isinstance(issued_at, (int, float))
                or time.time() - issued_at > _MAX_TOKEN_AGE_SECONDS):
            raise ReviewerAuthenticationError("Bearer token exceeds the maximum permitted age")
        token_tenant = claims.get("tid")
        if not isinstance(token_tenant, str) or token_tenant.lower() != self.config.tenant_id:
            raise ReviewerAuthenticationError("Token tenant does not match configured tenant")

        client_id = claims.get("azp") or claims.get("appid")
        if not isinstance(client_id, str) or client_id.lower() not in self.config.allowed_client_ids:
            raise ReviewerAuthenticationError("Token client application is not authorized")

        subject = claims.get("sub")
        if (not isinstance(subject, str) or not subject.strip()
                or len(subject) > 512 or any(ord(char) < 32 for char in subject)):
            raise ReviewerAuthenticationError("Token has no valid bounded stable subject")

        roles = claims.get("roles")
        contexts = claims.get("acrs")
        if (not isinstance(roles, list) or not roles
                or any(not isinstance(role, str) or not role for role in roles)
                or self.config.required_app_role not in roles):
            raise ReviewerAuthenticationError("Token lacks the required reviewer application role")
        if isinstance(contexts, str):
            contexts = [contexts]
        if (not isinstance(contexts, list)
                or any(not isinstance(item, str) for item in contexts)
                or self.config.required_auth_context not in contexts):
            raise ReviewerAuthenticationError("Required strong-authentication context is absent")

        return ReviewerPrincipal(
            issuer=self.config.issuer,
            subject=subject,
            tenant_id=self.config.tenant_id,
            client_id=client_id.lower(),
            token_roles=frozenset(roles),
            auth_contexts=frozenset(contexts),
            token_fingerprint=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        )


def authorize_reviewer(
    principal: ReviewerPrincipal,
    capability: str,
    principal_lookup: Callable[[tuple[str, str]], Mapping[str, Any] | None],
) -> Mapping[str, Any]:
    """Require current server-side enablement and capability, not token claims alone.

    principal_lookup must read the authoritative reviewer registry on every
    decision (or use a bounded, revocation-aware cache). Its record must contain
    enabled=True and a capabilities collection.
    """
    if not isinstance(capability, str) or not capability.strip():
        raise ReviewerAuthorizationError("A named reviewer capability is required")
    try:
        record = principal_lookup(principal.principal_id)
    except Exception:
        raise ReviewerAuthorizationError("Reviewer authorization lookup failed") from None
    if not isinstance(record, Mapping) or record.get("enabled") is not True:
        raise ReviewerAuthorizationError("Reviewer principal is disabled or unknown")
    if record.get("issuer") != principal.issuer or record.get("subject") != principal.subject:
        raise ReviewerAuthorizationError("Reviewer registry identity does not match authenticated principal")
    if record.get("tenant_id") != principal.tenant_id:
        raise ReviewerAuthorizationError("Reviewer registry tenant does not match authenticated principal")
    capabilities = record.get("capabilities")
    if not isinstance(capabilities, (set, frozenset, list, tuple)):
        raise ReviewerAuthorizationError("Reviewer capability record is invalid")
    if capability not in capabilities:
        raise ReviewerAuthorizationError("Reviewer lacks the required capability")
    return record
