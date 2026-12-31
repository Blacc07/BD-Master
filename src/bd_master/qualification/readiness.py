"""Read-only qualification readiness diagnostics for an individual company/pipeline."""
from __future__ import annotations

from bd_master.qualification.decision import PIPELINE_DIMENSIONS, evaluate_candidate
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload


def qualification_readiness(
    repository,
    company_id: str,
    pipeline: str,
    commercial_metrics: dict | None = None,
    *,
    as_of=None,
) -> dict:
    """Report evidence and metric gaps without persisting a qualification decision."""
    metrics = commercial_metrics or {}
    payload = build_reviewed_evidence_payload(
        repository, company_id, pipeline, metrics, as_of=as_of,
    )
    required_metrics = PIPELINE_DIMENSIONS[pipeline]
    supplied_metrics = payload["commercial_metrics"]
    unknown_metrics = sorted(set(supplied_metrics) - set(required_metrics))
    missing_metrics = sorted(set(required_metrics) - set(supplied_metrics))
    coverage = sum(
        required_metrics[name] for name in supplied_metrics if name in required_metrics
    )
    missing_checks = [
        name for name, status in payload["hard_checks"].items() if status != "PASS"
    ]
    buyer_mandate_present = any(
        item.get("claim") == "external_buying_mandate"
        for item in payload["evidence"]
    )

    preview = None
    validation_error = None
    try:
        decision = evaluate_candidate(payload)
        preview = {
            "status": decision.status,
            "submission_eligible": decision.submission_eligible,
            "opportunity_score": decision.opportunity_score,
            "evidence_confidence": decision.evidence_confidence,
            "confidence_band": decision.confidence_band,
            "reasons": list(decision.reasons),
        }
    except (TypeError, ValueError) as exc:
        validation_error = f"{type(exc).__name__}: {exc}"

    ready_for_decision = (
        not missing_checks
        and not unknown_metrics
        and coverage >= 0.60
        and buyer_mandate_present
        and validation_error is None
    )
    return {
        "company_id": company_id,
        "pipeline": pipeline,
        "readiness_status": (
            "READY_FOR_SUBMISSION_REVIEW" if preview and preview["submission_eligible"]
            else "READY_FOR_DECISION" if ready_for_decision
            else "NEEDS_EVIDENCE_OR_METRICS"
        ),
        "identity_status": payload["identity_status"],
        "hard_checks": payload["hard_checks"],
        "missing_hard_checks": missing_checks,
        "required_metric_names": sorted(required_metrics),
        "supplied_fresh_metric_names": sorted(supplied_metrics),
        "missing_metric_names": missing_metrics,
        "unknown_metric_names": unknown_metrics,
        "commercial_metric_coverage_weight": round(coverage, 4),
        "minimum_metric_coverage_weight": 0.60,
        "buyer_mandate_present": buyer_mandate_present,
        "missing_buyer_mandate": not buyer_mandate_present,
        "fresh_evidence_count": len(payload["evidence"]),
        "stale_evidence_excluded": payload["stale_evidence"],
        "stale_metrics_excluded": payload["stale_metrics"],
        "decision_preview": preview,
        "validation_error": validation_error,
        "decision_persisted": False,
        "submission_created": False,
    }
