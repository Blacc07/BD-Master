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
    "reviewer.administer": "reviewers:administer",
}


def authorize_reviewer_operation(
    principal: ReviewerPrincipal,
    operation: str,
    principal_lookup: Callable[[tuple[str, str]], Mapping[str, Any] | None],
) -> Mapping[str, Any]:
    """Authorize only a predeclared operation using its fixed capability."""
    if not isinstance(operation, str) or operation not in REVIEW_OPERATION_CAPABILITIES:
        raise ReviewerAuthorizationError("Reviewer operation is not recognized")
    capability = REVIEW_OPERATION_CAPABILITIES[operation]
    return authorize_reviewer(principal, capability, principal_lookup)
