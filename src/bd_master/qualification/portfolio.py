"""Read-only portfolio-level readiness reporting for both BD pipelines."""
from __future__ import annotations

from bd_master.models import Pipeline
from bd_master.qualification.readiness import qualification_readiness


def portfolio_readiness(repository, pipeline: str | None = None) -> dict:
    """Summarise evidence gaps and latest submissions without creating decisions."""
    pipelines = [Pipeline(pipeline).value] if pipeline else [
        Pipeline.MARKET_MAKING_HFT.value,
        Pipeline.CRYPTO_PAYMENTS.value,
    ]
    companies = repository.list_companies()
    submissions = repository.list_submissions()
    submitted = {
        (item["company_id"], item["pipeline"]): item
        for item in submissions
    }
    rows = []
    summaries = {
        item: {
            "pipeline": item,
            "company_count": 0,
            "hard_gate_complete_count": 0,
            "submission_eligible_count": 0,
            "companies_missing_hard_evidence": 0,
            "companies_missing_metrics": 0,
            "fresh_evidence_records": 0,
            "stale_evidence_records_excluded": 0,
            "stale_metric_records_excluded": 0,
        }
        for item in pipelines
    }

    for company in companies:
        for selected_pipeline in pipelines:
            current_submission = submitted.get((company["company_id"], selected_pipeline))
            latest_metrics = repository.list_reviewed_commercial_metrics(
                company["company_id"], selected_pipeline,
            )
            if not latest_metrics and current_submission:
                decision = current_submission.get("decision", {})
                score_breakdown = decision.get("score_breakdown", {})
                metric_provenance = decision.get("metric_provenance", {})
                if isinstance(score_breakdown, dict) and isinstance(metric_provenance, dict):
                    for metric_name, value in score_breakdown.items():
                        provenance = metric_provenance.get(metric_name)
                        if isinstance(provenance, dict):
                            latest_metrics[metric_name] = {
                                "value": value,
                                "source_url": provenance.get("source_url"),
                                "observed_at": provenance.get("observed_at"),
                                "method": provenance.get("method"),
                            }
            readiness = qualification_readiness(
                repository, company["company_id"], selected_pipeline, latest_metrics,
            )
            missing_checks = readiness["missing_hard_checks"]
            missing_metrics = readiness["missing_metric_names"]
            row = {
                "company_id": company["company_id"],
                "company_name": company["name"],
                "website": company["website"],
                "pipeline": selected_pipeline,
                "readiness_status": readiness["readiness_status"],
                "identity_status": readiness["identity_status"],
                "missing_hard_checks": missing_checks,
                "missing_metric_names": missing_metrics,
                "commercial_metric_coverage_weight": readiness["commercial_metric_coverage_weight"],
                "fresh_evidence_count": readiness["fresh_evidence_count"],
                "stale_evidence_excluded": readiness["stale_evidence_excluded"],
                "stale_metrics_excluded": readiness["stale_metrics_excluded"],
                "latest_submission": (
                    {
                        "decision_id": current_submission["decision_id"],
                        "status": current_submission["status"],
                        "opportunity_score": current_submission["opportunity_score"],
                        "evidence_confidence": current_submission["evidence_confidence"],
                        "evaluated_at": current_submission["evaluated_at"],
                    }
                    if current_submission else None
                ),
            }
            rows.append(row)
            summary = summaries[selected_pipeline]
            summary["company_count"] += 1
            summary["fresh_evidence_records"] += readiness["fresh_evidence_count"]
            summary["stale_evidence_records_excluded"] += len(readiness["stale_evidence_excluded"])
            summary["stale_metric_records_excluded"] += len(readiness["stale_metrics_excluded"])
            if not missing_checks:
                summary["hard_gate_complete_count"] += 1
            else:
                summary["companies_missing_hard_evidence"] += 1
            if missing_metrics:
                summary["companies_missing_metrics"] += 1
            if current_submission:
                summary["submission_eligible_count"] += 1

    return {
        "report_type": "READ_ONLY_PORTFOLIO_QUALIFICATION_READINESS",
        "company_count": len(companies),
        "pipeline_summaries": list(summaries.values()),
        "company_pipeline_rows": rows,
        "decision_persisted": False,
        "submissions_created": False,
        "limitations": [
            "Readiness is based only on fresh reviewed evidence currently stored in the database.",
            "Commercial metrics are not inferred; this report lists missing metrics when none are supplied to a decision run.",
            "A hard-gate-complete company is not automatically qualified or submission-eligible.",
            "Latest submissions reflect the latest stored decision snapshot and require ongoing evidence freshness.",
        ],
    }
