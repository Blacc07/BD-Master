import json
import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.hft_activity import assess_hft_first_party_observation


def make_assessment(source_url="https://www.example.com/markets", retrieved_at="2026-12-23T10:00:00+00:00"):
    observation = {
        "purpose": "institutional",
        "source_url": source_url,
        "page_title": "Institutional Markets",
        "extracted_text": "We provide market-making services to institutional clients.",
        "retrieved_at": retrieved_at,
        "status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }
    return assess_hft_first_party_observation(observation, official_website="https://example.com")


def test_hft_assessment_is_persisted_idempotently_and_audited(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    assessment = make_assessment()
    first = repo.save_hft_activity_assessment(company.company_id, assessment)
    second = repo.save_hft_activity_assessment(company.company_id, assessment)
    records = repo.list_hft_activity_assessments(company.company_id)
    assert first == second
    assert len(records) == 1
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] == 0
    assert records[0]["assessment"]["assessment"] == "DIRECT_ACTIVITY_LANGUAGE_CANDIDATE"
    events = repo.list_audit_events(company.company_id)
    assert [event["action"] for event in events].count("hft_activity_assessment_saved") == 1


def test_hft_assessment_cannot_be_saved_for_unknown_company(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft.sqlite3")
    with pytest.raises(KeyError, match="Unknown company"):
        repo.save_hft_activity_assessment("missing", make_assessment())


def test_hft_assessment_must_be_official_domain(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    with pytest.raises(ValueError, match="official website"):
        repo.save_hft_activity_assessment(
            company.company_id,
            make_assessment("https://example.com.attacker.test/markets"),
        )


def test_hft_assessment_must_remain_non_qualifying(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    assessment = make_assessment()
    assessment["qualification_usable"] = True
    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_hft_activity_assessment(company.company_id, assessment)


def test_hft_assessments_are_not_added_to_qualification_evidence(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    repo.save_hft_activity_assessment(company.company_id, make_assessment())
    with sqlite3.connect(tmp_path / "hft.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
