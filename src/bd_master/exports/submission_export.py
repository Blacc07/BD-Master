"""CSV export for the latest qualified internal lead submissions."""
from __future__ import annotations

import csv
import json
from pathlib import Path


def export_submissions(submissions: list[dict], destination: str | Path) -> Path:
    """Write only the supplied qualified-submission records to an internal CSV."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "company_id", "company_name", "website", "pipeline", "status",
            "opportunity_score", "evidence_confidence", "evaluated_at",
            "decision_maker_count", "decision_makers_json",
        ])
        for item in submissions:
            contacts = item.get("contacts", [])
            writer.writerow([
                item.get("company_id", ""),
                item.get("name", ""),
                item.get("website", ""),
                item.get("pipeline", ""),
                item.get("status", ""),
                item.get("opportunity_score", ""),
                item.get("evidence_confidence", ""),
                item.get("evaluated_at", ""),
                item.get("decision_maker_count", len(contacts)),
                json.dumps(contacts, ensure_ascii=False, sort_keys=True),
            ])
    return path
