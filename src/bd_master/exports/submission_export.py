"""CSV export for internal qualified leads and service-prospect candidates."""
from __future__ import annotations

import csv
import json
from pathlib import Path


def _spreadsheet_safe(value):
    """Prefix untrusted text that spreadsheet applications may execute as a formula."""
    if not isinstance(value, str):
        return value
    candidate = value.lstrip("\ufeff\x00\t\r\n ")
    if candidate.startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_submissions(submissions: list[dict], destination: str | Path) -> Path:
    """Write supplied internal lead/prospect records to CSV without authorizing outreach."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "opportunity_id", "company_id", "company_name", "website", "country", "pipeline", "service_id", "opportunity_type", "service_name", "status",
            "opportunity_score", "service_fit_score", "service_fit_score_method", "evidence_confidence", "evaluated_at",
            "submission_eligible", "outreach_authorized", "reviewed_evidence_count",
            "decision_maker_count", "decision_maker_candidate_count", "contact_research_status", "contact_research_next_step", "decision_maker_candidates_json", "next_action", "score_breakdown_json", "service_recommendation_json",
            "decision_makers_json", "business_opportunities_json", "service_recommendations_json", "matched_evidence_json", "evidence_dispositions_json", "excluded_evidence_json",
            "stale_evidence_json", "stale_metrics_json", "unavailable_sources_json",
        ])
        for item in submissions:
            contacts = item.get("contacts", [])
            evidence_dispositions = item.get("evidence_dispositions")
            if not isinstance(evidence_dispositions, list):
                recommendation = item.get("service_recommendation")
                evidence_dispositions = (
                    recommendation.get("evidence_dispositions", [])
                    if isinstance(recommendation, dict) else []
                )
            writer.writerow([
                _spreadsheet_safe(item.get("opportunity_id", "")),
                _spreadsheet_safe(item.get("company_id", "")),
                _spreadsheet_safe(item.get("name", "")),
                _spreadsheet_safe(item.get("website", "")),
                _spreadsheet_safe(item.get("country", "")),
                _spreadsheet_safe(item.get("pipeline", "")),
                _spreadsheet_safe(item.get("service_id", "")),
                _spreadsheet_safe(item.get("opportunity_type", "")),
                _spreadsheet_safe(item.get("service_name", "")),
                _spreadsheet_safe(item.get("status", "")),
                _spreadsheet_safe(item.get("opportunity_score", "")),
                _spreadsheet_safe(item.get("service_fit_score", "")),
                _spreadsheet_safe(item.get("service_fit_score_method", "")),
                _spreadsheet_safe(item.get("evidence_confidence", "")),
                _spreadsheet_safe(item.get("evaluated_at", "")),
                _spreadsheet_safe(item.get("submission_eligible", "")),
                _spreadsheet_safe(item.get("outreach_authorized", False)),
                _spreadsheet_safe(item.get("reviewed_evidence_count", "")),
                _spreadsheet_safe(item.get("decision_maker_count", len(contacts))),
                _spreadsheet_safe(item.get("decision_maker_candidate_count", 0)),
                _spreadsheet_safe(item.get("contact_research_status", "")),
                _spreadsheet_safe(item.get("contact_research_next_step", "")),
                json.dumps(item.get("decision_maker_candidates", []), ensure_ascii=False, sort_keys=True),
                _spreadsheet_safe(item.get("next_action", "")),
                json.dumps(item.get("score_breakdown", {}), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("service_recommendation", {}), ensure_ascii=False, sort_keys=True),
                json.dumps(contacts, ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("business_opportunities", []), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("service_recommendations", []), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("evidence", []), ensure_ascii=False, sort_keys=True),
                json.dumps(evidence_dispositions, ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("excluded_evidence", item.get("service_recommendation", {}).get("excluded_evidence", [])), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("stale_evidence", []), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("stale_metrics", []), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("unavailable_sources", []), ensure_ascii=False, sort_keys=True),
            ])
    return path


def export_submissions_jsonl(submissions: list[dict], destination: str | Path) -> Path:
    """Write one complete, machine-readable lead record per line.

    JSON Lines is the stable hand-off boundary for CRMs, automation runners and
    owner notification systems. Unlike CSV, nested evidence and contact records
    retain their native JSON types. This export never authorizes outreach.
    """
    if not isinstance(submissions, list):
        raise ValueError("submissions must be a list")
    lines = []
    for index, item in enumerate(submissions):
        if not isinstance(item, dict):
            raise ValueError(f"submission {index} must be an object")
        try:
            lines.append(json.dumps(
                item, ensure_ascii=False, sort_keys=True, allow_nan=False,
                separators=(",", ":"),
            ))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"submission {index} is not valid finite JSON data") from exc

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(line + "\\n" for line in lines)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return path
