"""External buying intent is tracked separately from automatic prospect qualification."""
from datetime import datetime, timezone

from bd_master.qualification.decision import (
    CHECK_EVIDENCE_CLAIMS,
    PIPELINE_CHECKS,
    evaluate_candidate,
)

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)


def test_external_buying_mandate_is_not_a_mandatory_lead_qualification_check():
    for pipeline in ("market_making_hft", "crypto_payments"):
        assert "external_buying_mandate" not in PIPELINE_CHECKS[pipeline]
        assert CHECK_EVIDENCE_CLAIMS[pipeline]["external_buying_mandate"] == "external_buying_mandate"


def test_absent_buying_mandate_does_not_create_a_false_buyer_claim_or_new_gate():
    decision = evaluate_candidate(
        {"pipeline": "crypto_payments", "hard_checks": {}, "evidence": []},
        as_of=NOW,
    )
    assert decision.buyer_mandate_evidence_present is False
    assert not any("external_buying_mandate" in reason for reason in decision.reasons)


def test_explicit_mandate_evidence_is_exposed_as_separate_buyer_context():
    decision = evaluate_candidate(
        {
            "pipeline": "crypto_payments",
            "hard_checks": {},
            "evidence": [{
                "source_name": "Official procurement notice",
                "source_url": "https://merchant.example/procurement",
                "observed_at": "2026-12-30T00:00:00+00:00",
                "excerpt": "Seeking an external stablecoin payment processor.",
                "source_reliability": 1.0,
                "claim": "external_buying_mandate",
            }],
        },
        as_of=NOW,
    )
    assert decision.buyer_mandate_evidence_present is True
    assert decision.submission_eligible is False
