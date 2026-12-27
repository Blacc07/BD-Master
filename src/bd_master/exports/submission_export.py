"""CSV export for the latest qualified internal lead submissions."""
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
    """Write only the supplied qualified-submission records to an internal CSV."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "company_id", "company_name", "website", "pipeline", "status",
            "opportunity_score", "evidence_confidence", "evaluated_at",
            "decision_maker_count", "decision_makers_json", "business_opportunities_json",
            "service_recommendations_json",
        ])
        for item in submissions:
            contacts = item.get("contacts", [])
            writer.writerow([
                _spreadsheet_safe(item.get("company_id", "")),
                _spreadsheet_safe(item.get("name", "")),
                _spreadsheet_safe(item.get("website", "")),
                _spreadsheet_safe(item.get("pipeline", "")),
                _spreadsheet_safe(item.get("status", "")),
                _spreadsheet_safe(item.get("opportunity_score", "")),
                _spreadsheet_safe(item.get("evidence_confidence", "")),
                _spreadsheet_safe(item.get("evaluated_at", "")),
                _spreadsheet_safe(item.get("decision_maker_count", len(contacts))),
                json.dumps(contacts, ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("business_opportunities", []), ensure_ascii=False, sort_keys=True),
                json.dumps(item.get("service_recommendations", []), ensure_ascii=False, sort_keys=True),
            ])
    return path
