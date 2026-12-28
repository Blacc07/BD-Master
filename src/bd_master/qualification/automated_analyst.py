"""Authenticated service identity and tamper-evident attribution for autonomous decisions.

The analyst is a software principal, not a human identity. A deployment must
provision a high-entropy secret through its secret manager; caller-supplied
actor labels are never treated as authentication.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from copy import deepcopy
from typing import Any

ANALYST_PRINCIPAL = "bd-master-automated-analyst"
ANALYST_VERSION = "1"
DECISION_POLICY_VERSION = "2026-12-25.1"
SECRET_ENV = "BD_MASTER_ANALYST_KEY"


class AnalystAuthenticationError(RuntimeError):
    """The autonomous analyst could not authenticate or sign its decision."""


def _secret_bytes(secret: str | bytes | None = None) -> bytes:
    value = secret if secret is not None else os.environ.get(SECRET_ENV)
    if isinstance(value, str):
        value = value.encode("utf-8")
    if not isinstance(value, bytes) or len(value) < 32:
        raise AnalystAuthenticationError(
            f"{SECRET_ENV} must contain at least 32 bytes of secret material"
        )
    return value


def _canonical(value: dict[str, Any]) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Decision must be finite, JSON-serializable data") from exc


def authenticate_automated_analyst(secret: str | bytes | None = None) -> dict[str, str]:
    """Return the authenticated software principal and non-secret key identifier."""
    key = _secret_bytes(secret)
    return {
        "principal": ANALYST_PRINCIPAL,
        "principal_type": "AUTOMATED_SERVICE",
        "analyst_version": ANALYST_VERSION,
        "authentication": "HMAC_SHA256_SERVICE_CREDENTIAL",
        "key_id": hashlib.sha256(key).hexdigest()[:16],
    }


def sign_automated_decision(
    decision: dict[str, Any], *, secret: str | bytes | None = None,
) -> dict[str, Any]:
    """Attach a verifiable service identity and HMAC signature to a decision snapshot."""
    if not isinstance(decision, dict):
        raise ValueError("Decision must be an object")
    key = _secret_bytes(secret)
    signed = deepcopy(decision)
    if "analyst_attribution" in signed:
        raise ValueError("Decision already contains analyst attribution")
    identity = authenticate_automated_analyst(key)
    attribution = {
        **identity,
        "decision_policy_version": DECISION_POLICY_VERSION,
        "signature_algorithm": "HMAC-SHA256",
    }
    signed["analyst_attribution"] = attribution
    signature = hmac.new(key, _canonical(signed), hashlib.sha256).hexdigest()
    signed["analyst_attribution"]["signature"] = signature
    return signed


def verify_automated_decision_signature(
    decision: dict[str, Any], *, secret: str | bytes | None = None,
) -> bool:
    """Verify both the authenticated principal metadata and the immutable payload MAC."""
    if not isinstance(decision, dict):
        return False
    attribution = decision.get("analyst_attribution")
    if not isinstance(attribution, dict):
        return False
    signature = attribution.get("signature")
    if not isinstance(signature, str) or len(signature) != 64:
        return False
    try:
        key = _secret_bytes(secret)
        expected_identity = authenticate_automated_analyst(key)
        if any(attribution.get(k) != v for k, v in expected_identity.items()):
            return False
        unsigned = deepcopy(decision)
        unsigned["analyst_attribution"].pop("signature", None)
        expected = hmac.new(key, _canonical(unsigned), hashlib.sha256).hexdigest()
    except (AnalystAuthenticationError, ValueError):
        return False
    return hmac.compare_digest(signature, expected)
