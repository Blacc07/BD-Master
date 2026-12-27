import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.policy import (
    MAKER_CHECKER_OPERATIONS,
    REVIEW_OPERATION_CAPABILITIES,
    authorize_independent_reviewer_operation,
    authorize_reviewer_operation,
)


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
SUBJECT = "reviewer-subject"
TENANT = "11111111-2222-3333-4444-555555555555"


def reviewer(subject=SUBJECT):
    return ReviewerPrincipal(
        issuer=ISSUER,
        subject=subject,
        tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def lookup_for(capabilities):
    return lambda principal_id: {
        "enabled": True,
        "issuer": principal_id[0],
        "subject": principal_id[1],
        "tenant_id": TENANT,
        "capabilities": frozenset(capabilities),
    }


@pytest.mark.parametrize("operation,capability", list(REVIEW_OPERATION_CAPABILITIES.items()))
def test_each_known_operation_maps_to_its_fixed_least_privilege_capability(operation, capability):
    if operation in MAKER_CHECKER_OPERATIONS:
        with pytest.raises(ReviewerAuthorizationError, match="requires maker-checker"):
            authorize_reviewer_operation(reviewer(), operation, lookup_for({capability}))
        return
    record = authorize_reviewer_operation(
        reviewer(), operation, lookup_for({capability})
    )
    assert capability in record["capabilities"]


@pytest.mark.parametrize("operation", [
    "",
    "signal.delete",
    "reviewer.admin",
    "signals:review",
    None,
])
def test_unknown_or_request_supplied_capability_is_not_an_operation(operation):
    with pytest.raises(ReviewerAuthorizationError, match="not recognized"):
        authorize_reviewer_operation(
            reviewer(), operation, lookup_for({"signals:review", "reviewer.administer"})
        )


def test_known_operation_fails_without_its_exact_capability():
    with pytest.raises(ReviewerAuthorizationError, match="maker-checker"):
        authorize_reviewer_operation(
            reviewer(), "signal.promote", lookup_for({"signals:review"})
        )


def test_maker_checker_rejects_same_authenticated_principal():
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        authorize_independent_reviewer_operation(
            reviewer(), "signal.promote", (ISSUER, SUBJECT),
            lookup_for({"companies:promote"}),
        )


def test_maker_checker_requires_valid_maker_identity():
    for invalid in (None, "reviewer", ("issuer",), (" ", "subject"), ("issuer", 4)):
        with pytest.raises(ReviewerAuthorizationError, match="maker identity"):
            authorize_independent_reviewer_operation(
                reviewer(), "signal.promote", invalid,
                lookup_for({"companies:promote"}),
            )


def test_maker_checker_allows_distinct_enabled_reviewer_with_capability():
    record = authorize_independent_reviewer_operation(
        reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
        lookup_for({"companies:promote"}),
    )
    assert record["enabled"] is True


def test_maker_checker_still_enforces_capability_after_identity_separation():
    with pytest.raises(ReviewerAuthorizationError, match="Maker principal lacks the required operation capability"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
            lookup_for({"signals:review"}),
        )

def test_maker_checker_rejects_disabled_or_wrong_tenant_maker():
    def disabled_lookup(principal_id):
        return {
            "enabled": False,
            "issuer": principal_id[0],
            "subject": principal_id[1],
            "tenant_id": TENANT,
            "capabilities": {"companies:promote"},
        }

    with pytest.raises(ReviewerAuthorizationError, match="disabled, unknown"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
            disabled_lookup,
        )

    def wrong_tenant_lookup(principal_id):
        return {
            "enabled": True,
            "issuer": principal_id[0],
            "subject": principal_id[1],
            "tenant_id": "99999999-2222-3333-4444-555555555555",
            "capabilities": {"companies:promote"},
        }

    with pytest.raises(ReviewerAuthorizationError, match="disabled, unknown"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
            wrong_tenant_lookup,
        )


def test_maker_checker_rejects_lookup_failure_without_leaking_details():
    def failed_lookup(_principal_id):
        raise RuntimeError("sensitive database connection detail")

    with pytest.raises(ReviewerAuthorizationError, match="lookup failed") as error:
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
            failed_lookup,
        )
    assert "sensitive" not in str(error.value)


def test_maker_checker_rejects_maker_from_different_issuer():
    with pytest.raises(ReviewerAuthorizationError, match="authenticated tenant"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote",
            ("https://other-tenant.example/issuer", SUBJECT),
            lookup_for({"companies:promote"}),
        )




def test_maker_checker_authorization_rejects_read_only_operations():
    with pytest.raises(ReviewerAuthorizationError, match="does not permit maker-checker"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "audit.read", (ISSUER, SUBJECT),
            lookup_for({"audit:read"}),
        )



def test_operation_capability_policy_cannot_be_mutated_at_runtime():
    with pytest.raises(TypeError):
        REVIEW_OPERATION_CAPABILITIES["signal.review"] = "companies:promote"
