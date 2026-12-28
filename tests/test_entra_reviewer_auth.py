from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from bd_master.auth import entra


TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
AUDIENCE = "api://bd-master-review"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"
PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return type("SigningKey", (), {"key": PRIVATE_KEY.public_key()})()


def config():
    return entra.EntraReviewerConfig.from_env({
        "BD_REVIEW_ENTRA_TENANT_ID": TENANT,
        "BD_REVIEW_ENTRA_AUDIENCE": AUDIENCE,
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT,
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
        "BD_REVIEW_ENTRA_REQUIRED_APP_ROLE": "Reviewer",
    })


def claims(**overrides):
    now = datetime.now(timezone.utc)
    result = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "stable-subject-opaque",
        "tid": TENANT,
        "ver": "2.0",
        "azp": CLIENT,
        "roles": ["Reviewer"],
        "acrs": ["c1"],
        "iat": int((now - timedelta(seconds=30)).timestamp()),
        "nbf": int((now - timedelta(seconds=30)).timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    result.update(overrides)
    return result


def token(payload=None, key=PRIVATE_KEY, algorithm="RS256", headers=None):
    return jwt.encode(payload or claims(), key, algorithm=algorithm, headers=headers)


def authenticator():
    return entra.EntraReviewerAuthenticator(config(), jwks_client=FakeJwks())


def test_config_requires_single_tenant_and_all_runtime_values():
    with pytest.raises(entra.ReviewerAuthenticationError):
        entra.EntraReviewerConfig.from_env({})
    configured = config()
    assert configured.issuer == ISSUER
    assert configured.jwks_url == f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys"
    with pytest.raises(entra.ReviewerAuthenticationError):
        entra.EntraReviewerConfig.from_env({
            "BD_REVIEW_ENTRA_TENANT_ID": "common",
            "BD_REVIEW_ENTRA_AUDIENCE": AUDIENCE,
            "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT,
            "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
        })


def test_authentication_verifies_real_signature_and_returns_stable_principal():
    raw_token = token()
    principal = authenticator().authenticate(raw_token)
    assert principal.principal_id == (ISSUER, "stable-subject-opaque")
    assert principal.token_roles == frozenset({"Reviewer"})
    assert principal.auth_contexts == frozenset({"c1"})
    import hashlib
    assert principal.token_fingerprint == hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    assert len(principal.token_fingerprint) == 64


@pytest.mark.parametrize("overrides", [
    {"tid": "99999999-2222-3333-4444-555555555555"},
    {"iss": "https://login.microsoftonline.com/common/v2.0"},
    {"aud": "api://some-other-api"},
    {"ver": "1.0"},
    {"azp": "unapproved-client"},
    {"roles": []},
    {"roles": "Reviewer"},
    {"roles": ["Researcher"]},
    {"acrs": ["c2"]},
    {"acrs": None},
    {"sub": " "},
    {"sub": "invalid\nsubject"},
    {"sub": "s" * 513},
    {"nbf": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())},
    {"iat": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())},
    {"exp": int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp())},
])
def test_authentication_rejects_invalid_signed_claims(overrides):
    with pytest.raises(entra.ReviewerAuthenticationError):
        authenticator().authenticate(token(claims(**overrides)))


def test_authentication_rejects_token_older_than_ninety_minutes():
    old_iat = int((datetime.now(timezone.utc) - timedelta(minutes=91)).timestamp())
    with pytest.raises(entra.ReviewerAuthenticationError, match="maximum permitted age"):
        authenticator().authenticate(token(claims(iat=old_iat)))


def test_authentication_rejects_wrong_signature_and_unsupported_algorithm():
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(entra.ReviewerAuthenticationError):
        authenticator().authenticate(token(key=other_key))
    with pytest.raises(entra.ReviewerAuthenticationError):
        authenticator().authenticate(token(algorithm="HS256", key="test-only-shared-secret-material-at-least-32-bytes"))


def test_authentication_hides_jwks_and_jwt_errors():
    class BrokenJwks:
        def get_signing_key_from_jwt(self, value):
            raise RuntimeError("sensitive token detail")
    with pytest.raises(entra.ReviewerAuthenticationError, match="verification failed") as error:
        entra.EntraReviewerAuthenticator(config(), jwks_client=BrokenJwks()).authenticate(token())
    assert "sensitive" not in str(error.value)


def test_authentication_rejects_oversized_or_missing_token():
    for value in ("", None, "x" * 32769):
        with pytest.raises(entra.ReviewerAuthenticationError):
            authenticator().authenticate(value)


def principal():
    return entra.ReviewerPrincipal(
        issuer=ISSUER, subject="stable-subject-opaque", tenant_id=TENANT,
        client_id=CLIENT, token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def test_authorization_requires_live_enabled_server_record_and_capability():
    seen = []
    def lookup(key):
        seen.append(key)
        return {"enabled": True, "issuer": key[0], "subject": key[1], "tenant_id": TENANT, "capabilities": {"review:signals"}}
    record = entra.authorize_reviewer(principal(), "review:signals", lookup)
    assert record["enabled"] is True
    assert seen == [(ISSUER, "stable-subject-opaque")]


@pytest.mark.parametrize("record", [
    None,
    {"enabled": False, "capabilities": {"review:signals"}},
    {"enabled": True, "capabilities": {"read:signals"}},
    {"enabled": True, "capabilities": "review:signals"},
])
def test_authorization_fails_closed(record):
    with pytest.raises(entra.ReviewerAuthorizationError):
        entra.authorize_reviewer(principal(), "review:signals", lambda key: record)


def test_authorization_lookup_failure_fails_closed():
    def unavailable(_):
        raise RuntimeError("database unavailable")
    with pytest.raises(entra.ReviewerAuthorizationError, match="lookup failed"):
        entra.authorize_reviewer(principal(), "review:signals", unavailable)

def test_config_normalizes_guid_client_ids_case_insensitively():
    configured = entra.EntraReviewerConfig.from_env({
        "BD_REVIEW_ENTRA_TENANT_ID": TENANT.upper(),
        "BD_REVIEW_ENTRA_AUDIENCE": AUDIENCE,
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT.upper(),
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
        "BD_REVIEW_ENTRA_REQUIRED_APP_ROLE": "Reviewer",
    })
    assert configured.tenant_id == TENANT
    assert configured.allowed_client_ids == frozenset({CLIENT})
    uppercase_client_token = token(claims(azp=CLIENT.upper()))
    assert authenticator().authenticate(uppercase_client_token).client_id == CLIENT

def test_config_normalizes_tenant_guid_in_issuer_and_jwks_urls():
    uppercase_tenant = "ABCDEFAB-1234-ABCD-5678-ABCDEFABCDEF"
    normalized_tenant = uppercase_tenant.lower()
    configured = entra.EntraReviewerConfig.from_env({
        "BD_REVIEW_ENTRA_TENANT_ID": uppercase_tenant,
        "BD_REVIEW_ENTRA_AUDIENCE": AUDIENCE,
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT,
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
        "BD_REVIEW_ENTRA_REQUIRED_APP_ROLE": "Reviewer",
    })
    assert configured.tenant_id == normalized_tenant
    assert configured.issuer == f"https://login.microsoftonline.com/{normalized_tenant}/v2.0"
    assert configured.jwks_url == (
        f"https://login.microsoftonline.com/{normalized_tenant}/discovery/v2.0/keys"
    )

def test_authorization_rejects_registry_record_for_different_subject():
    record = {
        "enabled": True,
        "issuer": ISSUER,
        "subject": "another-user",
        "tenant_id": TENANT,
        "capabilities": {"review:signals"},
    }
    with pytest.raises(entra.ReviewerAuthorizationError, match="identity does not match"):
        entra.authorize_reviewer(principal(), "review:signals", lambda key: record)




def test_authentication_rejects_unsupported_critical_jwt_header_extensions():
    with pytest.raises(entra.ReviewerAuthenticationError):
        authenticator().authenticate(token(headers={"crit": ["unsupported-extension"]}))
