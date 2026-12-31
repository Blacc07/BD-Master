import csv
import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.exports.commercial_intelligence import export_commercial_intelligence_brief
from bd_master.models import Company


def test_export_brief_combines_public_roles_contacts_and_activity(tmp_path):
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
    repo.save_commercial_signal_candidate({
        "company_id": company.company_id,
        "service_id": "crypto-payment-infrastructure",
        "signal_type": "PAYMENT_PLATFORM_ACTIVITY",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "source_url": "https://example.org/payments",
        "source_excerpt": "The platform operates merchant checkout.",
        "interpretation": "First-party payment-platform activity; integration fit requires review.",
        "entity_attribution": "COMPANY_VERIFIED",
    })
    destination = tmp_path / "exports" / "brief.csv"
    result = export_commercial_intelligence_brief(repo, company.company_id, destination)
    assert result["rows_written"] == 3
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    payment = next(row for row in rows if row["service_id"] == "crypto-payment-infrastructure")
    assert payment["company_name"] == "Example Protocol"
    assert "Ada Example" in payment["decision_makers"]
    assert "https://www.linkedin.com/in/ada-example" in payment["decision_maker_profiles"]
    assert "OFFICIAL_CONTACT_FORM" in payment["public_contact_channels"]
    assert "PAYMENT_PLATFORM_ACTIVITY" in payment["commercial_signals"]
    assert payment["outreach_sent"] == "false"


def test_export_brief_refuses_to_overwrite_existing_file(tmp_path):
    repo = SQLiteRepository(tmp_path / "brief-no-overwrite.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    repo.save_company(company)
    destination = tmp_path / "existing.csv"
    destination.write_text("preserve me", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_commercial_intelligence_brief(repo, company.company_id, destination)
    assert destination.read_text(encoding="utf-8") == "preserve me"


def test_export_brief_includes_source_backed_cross_company_role_history(tmp_path):
    repo = SQLiteRepository(tmp_path / "brief-history.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    other = Company("Second Protocol", "https://second.example")
    repo.save_company(company)
    repo.save_company(other)
    profile = "https://www.linkedin.com/in/ada-example"
    repo.save_person_relationship_candidates(company.company_id, "crypto-payment-infrastructure", [{
        "full_name": "Ada Example", "observed_title": "Head of Payments",
        "opportunity_type": "crypto_payments_integration",
        "source_url": "https://example.org/team",
        "source_excerpt": "Ada Example — Head of Payments",
        "profile_urls": [profile],
        "first_observed_at": "2026-12-30T12:00:00+00:00",
        "last_verified_at": "2026-12-30T12:00:00+00:00",
    }])
    repo.save_person_relationship_candidates(other.company_id, "hft-market-making", [{
        "full_name": "Ada Example", "observed_title": "Founder and CEO",
        "opportunity_type": "hft",
        "source_url": "https://second.example/team",
        "source_excerpt": "Ada Example — Founder and CEO",
        "profile_urls": [profile],
        "first_observed_at": "2026-12-30T12:00:00+00:00",
        "last_verified_at": "2026-12-30T12:00:00+00:00",
    }])
    destination = tmp_path / "brief-history.csv"
    export_commercial_intelligence_brief(repo, company.company_id, destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    payment = next(row for row in rows if row["service_id"] == "crypto-payment-infrastructure")
    assert "Second Protocol" in payment["decision_maker_role_history"]
    assert "Founder and CEO" in payment["decision_maker_role_history"]
    assert "UNKNOWN" in payment["decision_maker_role_history"]
    assert "start unknown" in payment["decision_maker_role_history"]
