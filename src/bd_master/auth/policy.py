"""Explicit allowlist mapping reviewer operations to least-privilege capabilities."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from bd_master.auth.entra import (
    ReviewerAuthorizationError,
    ReviewerPrincipal,
    authorize_reviewer,
)


# Routes must authorize a named operation, never accept a capability name from
# a request parameter or infer privileges from token role claims.
REVIEW_OPERATION_CAPABILITIES: Mapping[str, str] = {
    "signal.read": "signals:read",
    "signal.review": "signals:review",
    "signal.promote": "companies:promote",
    "first_party_verification.review": "evidence:review",
    "commercial_metric.review": "metrics:review",
    "hft_corroboration.review": "evidence:review",
    "hft_independent_evidence.review": "evidence:review",
    "payment_claim.review": "metrics:review",
    "public_contact.review": "contacts:review",
    "reviewed_metric.create": "metrics:review",
    "audit.read": "audit:read",
    "reviewer.administer": "reviewers:administer",
}


MAKER_CHECKER_OPERATIONS = frozenset({
    "signal.promote",
    "first_party_verification.review",
    "commercial_metric.review",
    "hft_corroboration.review",
    "hft_independent_evidence.review",
    "payment_claim.review",
    "public_contact.review",
    "reviewed_metric.create",
    "reviewer.administer",
})


def authorize_reviewer_operation(
    principal: ReviewerPrincipal,
    operation: str,
    principal_lookup: Callable[[tuple[str, str]], Mapping[str, Any] | None],
) -> Mapping[str, Any]:
    """Authorize only a predeclared operation using its fixed capability."""
    if not isinstance(operation, str) or operation not in REVIEW_OPERATION_CAPABILITIES:
        raise ReviewerAuthorizationError("Reviewer operation is not recognized")
    if operation in MAKER_CHECKER_OPERATIONS:
        raise ReviewerAuthorizationError("Reviewer operation requires maker-checker authorization")
    capability = REVIEW_OPERATION_CAPABILITIES[operation]
    return authorize_reviewer(principal, capability, principal_lookup)


def authorize_independent_reviewer_operation(
    principal: ReviewerPrincipal,
    operation: str,
    maker_principal_id: tuple[str, str],
    principal_lookup: Callable[[tuple[str, str]], Mapping[str, Any] | None],
) -> Mapping[str, Any]:
    """Enforce maker-checker separation before authorizing an approval operation."""
    if (not isinstance(maker_principal_id, tuple) or len(maker_principal_id) != 2
            or any(not isinstance(value, str) or not value.strip()
                   for value in maker_principal_id)):
        raise ReviewerAuthorizationError("A stable maker identity is required")
    if principal.principal_id == maker_principal_id:
        raise ReviewerAuthorizationError("A reviewer cannot approve their own action")
    if not isinstance(operation, str) or operation not in REVIEW_OPERATION_CAPABILITIES:
        raise ReviewerAuthorizationError("Reviewer operation is not recognized")
    capability = REVIEW_OPERATION_CAPABILITIES[operation]
    return authorize_reviewer(principal, capability, principal_lookup)
