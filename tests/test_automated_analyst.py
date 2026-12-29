import copy

import pytest

from bd_master.qualification.automated_analyst import (
    ANALYST_PRINCIPAL,
    AnalystAuthenticationError,
    authenticate_automated_analyst,
    sign_automated_decision,
    verify_automated_decision_signature,
)


KEY = "test-only-secret-material-that-is-at-least-32-bytes-long"
DECISION = {
    "pipeline": "crypto_payments",
    "status": "QUALIFIED_MEDIUM",
    "submission_eligible": True,
    "opportunity_score": 68.5,
    "evidence_confidence": 91.0,
    "reasons": ["Evidence and commercial thresholds passed"],
}


def test_automated_analyst_requires_high_entropy_service_credential(monkeypatch):
    monkeypatch.delenv("BD_MASTER_ANALYST_KEY", raising=False)
    with pytest.raises(AnalystAuthenticationError, match="at least 32 bytes"):
        authenticate_automated_analyst()
    with pytest.raises(AnalystAuthenticationError, match="at least 32 bytes"):
        authenticate_automated_analyst("too-short")


def test_automated_analyst_signs_and_verifies_decision():
    signed = sign_automated_decision(DECISION, secret=KEY)

    assert signed["analyst_attribution"]["principal"] == ANALYST_PRINCIPAL
    assert signed["analyst_attribution"]["principal_type"] == "AUTOMATED_SERVICE"
    assert signed["analyst_attribution"]["authentication"] == "HMAC_SHA256_SERVICE_CREDENTIAL"
    assert signed["analyst_attribution"]["signature_algorithm"] == "HMAC-SHA256"
    assert verify_automated_decision_signature(signed, secret=KEY)
    assert DECISION == {
        "pipeline": "crypto_payments",
        "status": "QUALIFIED_MEDIUM",
        "submission_eligible": True,
        "opportunity_score": 68.5,
        "evidence_confidence": 91.0,
        "reasons": ["Evidence and commercial thresholds passed"],
    }


def test_automated_analyst_signature_detects_tampering_and_wrong_key():
    signed = sign_automated_decision(DECISION, secret=KEY)
    tampered = copy.deepcopy(signed)
    tampered["opportunity_score"] = 99.0

    assert not verify_automated_decision_signature(tampered, secret=KEY)
    assert not verify_automated_decision_signature(signed, secret=KEY + "-wrong")
    assert not verify_automated_decision_signature(signed)


def test_automated_analyst_refuses_to_overwrite_existing_attribution():
    signed = sign_automated_decision(DECISION, secret=KEY)
    with pytest.raises(ValueError, match="already contains"):
        sign_automated_decision(signed, secret=KEY)


def test_automated_analyst_rejects_non_json_and_non_finite_decisions():
    with pytest.raises(ValueError, match="JSON-serializable"):
        sign_automated_decision({"value": object()}, secret=KEY)
    with pytest.raises(ValueError, match="JSON-serializable"):
        sign_automated_decision({"value": float("nan")}, secret=KEY)
