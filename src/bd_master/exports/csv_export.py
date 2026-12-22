"""CSV export for qualified/reviewable pipeline opportunities."""
import csv
from pathlib import Path
from bd_master.models import Company


def export_companies(companies: list[Company], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["company_id", "company_name", "website", "pipeline", "status", "score", "evidence_count", "contacts_count"])
        for company in companies:
            for opportunity in company.opportunities:
                writer.writerow([
                    company.company_id, company.name, company.website,
                    opportunity.pipeline.value, opportunity.status.value,
                    opportunity.score, len(opportunity.evidence), len(company.contacts),
                ])
    return path
