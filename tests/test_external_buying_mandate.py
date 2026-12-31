"""External procurement intent is not part of BD Master's prospect qualification."""
from datetime import datetime, timezone

from bd_master.qualification.decision import (
    CHECK_EVIDENCE_CLAIMS,
    PIPELINE_CHECKS,
    evaluate_candidate,
)

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)


def test_external_buying_mandate_is_not_a_qualification_check_or_evidence_mapping():
    for pipeline in ("market_making_hft", "crypto_payments"):
        assert "external_buying_mandate" not in PIPELINE_CHECKS[pipeline]
        assert "external_buying_mandate" not in CHECK_EVIDENCE_CLAIMS[pipeline]


def test_external_buying_mandate_evidence_does_not_change_qualification_gates():
    baseline = evaluate_candidate(
        {"pipeline": "crypto_payments", "hard_checks": {}, "evidence": []},
        as_of=NOW,
    )
    with_unrelated_claim = evaluate_candidate(
        {
            "pipeline": "crypto_payments",
            "hard_checks": {},
            "evidence": [{
                "source_name": "Example page",
                "source_url": "https://merchant.example/about",
                "observed_at": "2026-12-30T00:00:00+00:00",
                "excerpt": "Seeking an external stablecoin payment processor.",
                "source_reliability": 1.0,
                "claim": "external_buying_mandate",
            }],
        },
        as_of=NOW,
    )
    assert with_unrelated_claim.submission_eligible == baseline.submission_eligible
    assert with_unrelated_claim.status == baseline.status
    assert not any("external_buying_mandate" in reason for reason in with_unrelated_claim.reasons)
    assert not hasattr(with_unrelated_claim, "buyer_mandate_evidence_present")
