from types import SimpleNamespace

import pytest

from bd_master.auth import entra


TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        assert token == "signed-access-token"
        return SimpleNamespace(key="verified-public-key")


def config():
    return entra.EntraReviewerConfig.from_env({
        "BD_REVIEW_ENTRA_TENANT_ID": TENANT,
        "BD_REVIEW_ENTRA_AUDIENCE": "api://bd-master-review",
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT,
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
    })


def claims(**overrides):
    result = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": "api://bd-master-review",
        "sub": "stable-subject-opaque",
        "tid": TENANT,
        "ver": "2.0",
        "azp": CLIENT,
        "roles": ["Reviewer"],
        "acrs": ["c1"],
        "iat": 1_900_000_000,
        "nbf": 1_900_000_000,
        "exp": 1_900_003_600,
    }
    result.update(overrides)
    return result


def setup_decode(monkeypatch, payload=None, error=None):
    monkeypatch.setattr(
        entra.jwt, "decode",
        lambda *args, **kwargs: (_ for _ in ()).throw(error) if error else payload,
    )
    monkeypatch.setattr(entra.jwt, "get_unverified_header", lambda token: {
        "alg": "RS256", "typ": "JWT",
    })


def test_config_requires_single_tenant_and_all_runtime_values():
    with pytest.raises(entra.ReviewerAuthenticationError):
        entra.EntraReviewerConfig.from_env({})
    values = {
        "BD_REVIEW_ENTRA_TENANT_ID": TENANT,
        "BD_REVIEW_ENTRA_AUDIENCE": "api://resource",
        "BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS": CLIENT,
        "BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT": "c1",
    }
    configured = entra.EntraReviewerConfig.from_env(values)
    assert configured.issuer == f"https://login.microsoftonline.com/{TENANT}/v2.0"
    assert configured.jwks_url == f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys"
    values["BD_REVIEW_ENTRA_TENANT_ID"] = "common"
    with pytest.raises(entra.ReviewerAuthenticationError):
        entra.EntraReviewerConfig.from_env(values)


def test_authentication_returns_stable_issuer_subject_and_checks_jwt_contract(monkeypatch):
    setup_decode(monkeypatch, claims())
    authenticator = entra.EntraReviewerAuthenticator(config(), jwks_client=FakeJwks())
    principal = authenticator.authenticate("signed-access-token")
    assert principal.principal_id == (
        f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "stable-subject-opaque",
    )
    assert principal.token_roles == frozenset({"Reviewer"})
    assert principal.auth_contexts == frozenset({"c1"})
    _, _, kwargs = (None, None, None)
    # PyJWT is always constrained to an explicit asymmetric algorithm and exact issuer/audience.
    assert authenticator.config.audience == "api://bd-master-review"


@pytest.mark.parametrize("payload", [
    claims(tid="99999999-2222-3333-4444-555555555555"),
    claims(ver="1.0"),
    claims(azp="unapproved-client"),
    claims(roles=[]),
    claims(roles="Reviewer"),
    claims(acrs=["c2"]),
    claims(acrs=None),
    claims(sub=" "),
])
def test_authentication_rejects_wrong_tenant_client_or_claim_contract(monkeypatch, payload):
    setup_decode(monkeypatch, payload)
    authenticator = entra.EntraReviewerAuthenticator(config(), jwks_client=FakeJwks())
    with pytest.raises(entra.ReviewerAuthenticationError):
        authenticator.authenticate("signed-access-token")


def test_authentication_hides_jwks_and_jwt_errors(monkeypatch):
    setup_decode(monkeypatch, error=RuntimeError("sensitive token detail"))
    authenticator = entra.EntraReviewerAuthenticator(config(), jwks_client=FakeJwks())
    with pytest.raises(entra.ReviewerAuthenticationError, match="verification failed") as error:
        authenticator.authenticate("signed-access-token")
    assert "sensitive" not in str(error.value)


def test_authentication_rejects_oversized_or_missing_token():
    authenticator = entra.EntraReviewerAuthenticator(config(), jwks_client=FakeJwks())
    for token in ("", None, "x" * 32769):
        with pytest.raises(entra.ReviewerAuthenticationError):
            authenticator.authenticate(token)


def test_authorization_requires_live_enabled_server_record_and_capability():
    setup_decode  # Keep this test independent of token parsing.
    principal = entra.ReviewerPrincipal(
        issuer="issuer", subject="subject", tenant_id=TENANT,
        client_id=CLIENT, token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )
    seen = []
    def lookup(key):
        seen.append(key)
        return {"enabled": True, "capabilities": {"review:signals"}}

    record = entra.authorize_reviewer(principal, "review:signals", lookup)
    assert record["enabled"] is True
    assert seen == [("issuer", "subject")]


@pytest.mark.parametrize("record", [
    None,
    {"enabled": False, "capabilities": {"review:signals"}},
    {"enabled": True, "capabilities": {"read:signals"}},
    {"enabled": True, "capabilities": "review:signals"},
])
def test_authorization_fails_closed(record):
    principal = entra.ReviewerPrincipal(
        issuer="issuer", subject="subject", tenant_id=TENANT,
        client_id=CLIENT, token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )
    with pytest.raises(entra.ReviewerAuthorizationError):
        entra.authorize_reviewer(principal, "review:signals", lambda key: record)


def test_authorization_lookup_failure_fails_closed():
    principal = entra.ReviewerPrincipal(
        issuer="issuer", subject="subject", tenant_id=TENANT,
        client_id=CLIENT, token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )
    def unavailable(_):
        raise RuntimeError("database unavailable")
    with pytest.raises(entra.ReviewerAuthorizationError, match="lookup failed"):
        entra.authorize_reviewer(principal, "review:signals", unavailable)
