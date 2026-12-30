"""External buying intent is a mandatory, evidence-backed submission gate."""
from datetime import datetime, timezone

import pytest

from bd_master.qualification.decision import (
    CHECK_EVIDENCE_CLAIMS,
    PIPELINE_CHECKS,
    evaluate_candidate,
)


@pytest.mark.parametrize("pipeline", ["market_making_hft", "crypto_payments"])
def test_both_service_pipelines_require_external_buying_mandate(pipeline):
    assert "external_buying_mandate" in PIPELINE_CHECKS[pipeline]
    assert CHECK_EVIDENCE_CLAIMS[pipeline]["external_buying_mandate"] == "external_buying_mandate"


@pytest.mark.parametrize("pipeline", ["market_making_hft", "crypto_payments"])
def test_buying_mandate_check_cannot_pass_without_matching_evidence(pipeline):
    with pytest.raises(ValueError, match="external_buying_mandate"):
        evaluate_candidate(
            {
                "pipeline": pipeline,
                "hard_checks": {"external_buying_mandate": "PASS"},
                "evidence": [],
            },
            as_of=datetime(2026, 12, 30, tzinfo=timezone.utc),
        )


@pytest.mark.parametrize("pipeline", ["market_making_hft", "crypto_payments"])
def test_missing_buying_mandate_is_unknown_not_a_pass(pipeline):
    decision = evaluate_candidate(
        {"pipeline": pipeline, "hard_checks": {}, "evidence": []},
        as_of=datetime(2026, 12, 30, tzinfo=timezone.utc),
    )
    assert decision.submission_eligible is False
    assert any("external_buying_mandate" in reason for reason in decision.reasons)
