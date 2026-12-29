"""Deprecated unsafe reviewer administration entry points.

All reviewer provisioning and revocation must now be initiated as a persisted
maker-authored request and completed by an independently authenticated checker.
See :mod:`bd_master.auth.admin_requests`.
"""
from __future__ import annotations

from bd_master.auth.entra import ReviewerAuthorizationError


def provision_reviewer(*args, **kwargs):
    """Reject legacy calls that accept a caller-supplied maker identity."""
    raise ReviewerAuthorizationError(
        "Direct reviewer provisioning is disabled; create and approve a persisted maker request"
    )


def revoke_reviewer(*args, **kwargs):
    """Reject legacy calls that accept a caller-supplied maker identity."""
    raise ReviewerAuthorizationError(
        "Direct reviewer revocation is disabled; create and approve a persisted maker request"
    )
