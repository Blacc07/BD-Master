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
    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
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
    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
        authorize_independent_reviewer_operation(
            reviewer("checker-subject"), "signal.promote", (ISSUER, SUBJECT),
            lookup_for({"signals:review"}),
        )
