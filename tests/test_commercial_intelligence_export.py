import csv
import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.exports.commercial_intelligence import export_commercial_intelligence_brief
from bd_master.models import Company


def test_export_brief_combines_procurement_people_and_contacts(tmp_path):
    repo = SQLiteRepository(tmp_path / "brief.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    repo.save_company(company)
    repo.save_person_relationship_candidates(company.company_id, "crypto-payment-infrastructure", [{
        "full_name": "Ada Example", "observed_title": "Head of Payments",
        "opportunity_type": "crypto_payments_integration",
        "source_url": "https://example.org/team",
        "source_excerpt": "Ada Example — Head of Payments",
        "profile_urls": ["https://www.linkedin.com/in/ada-example"],
        "first_observed_at": "2026-12-30T12:00:00+00:00",
        "last_verified_at": "2026-12-30T12:00:00+00:00",
    }])
    repo.save_contact_channel_candidates(company.company_id, [{
        "channel_type": "OFFICIAL_CONTACT_FORM",
        "channel_value": "https://example.org/contact",
        "source_url": "https://example.org/contact",
        "source_excerpt": "Use this form for business partnerships.",
        "verification_status": "PUBLISHED_BY_COMPANY",
    }])
    repo.save_procurement_candidate({
        "company_id": company.company_id,
        "service_id": "crypto-payment-infrastructure",
        "title": "Payment processor RFP",
        "procurement_status": "OPEN_RFP",
        "source_url": "https://example.org/rfp",
        "excerpt": "External payment processors are invited to submit proposals.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "source_verified": True,
        "company_attribution_verified": True,
        "service_attribution_verified": True,
        "opportunity_type": "crypto_payments_integration",
    })
    destination = tmp_path / "exports" / "brief.csv"
    result = export_commercial_intelligence_brief(repo, company.company_id, destination)
    assert result["rows_written"] == 1
    with destination.open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["company_name"] == "Example Protocol"
    assert "Ada Example" in row["decision_makers"]
    assert "https://www.linkedin.com/in/ada-example" in row["decision_maker_profiles"]
    assert "OFFICIAL_CONTACT_FORM" in row["public_contact_channels"]
    assert row["procurement_status"] == "OPEN_RFP"
    assert row["outreach_sent"] == "false"


def test_export_brief_refuses_to_overwrite_existing_file(tmp_path):
    repo = SQLiteRepository(tmp_path / "brief-no-overwrite.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    repo.save_company(company)
    destination = tmp_path / "existing.csv"
    destination.write_text("preserve me", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_commercial_intelligence_brief(repo, company.company_id, destination)
    assert destination.read_text(encoding="utf-8") == "preserve me"


def test_procurement_candidate_rejects_opportunity_service_mismatch(tmp_path):
    repo = SQLiteRepository(tmp_path / "procurement-mismatch.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    repo.save_company(company)
    with pytest.raises(ValueError, match="belong to the selected service"):
        repo.save_procurement_candidate({
            "company_id": company.company_id,
            "service_id": "crypto-payment-infrastructure",
            "title": "Market maker RFP",
            "procurement_status": "OPEN_RFP",
            "source_url": "https://example.org/rfp",
            "excerpt": "External providers are invited to submit proposals.",
            "observed_at": "2026-12-30T12:00:00+00:00",
            "source_verified": True,
            "company_attribution_verified": True,
            "service_attribution_verified": True,
            "opportunity_type": "hft",
        })
