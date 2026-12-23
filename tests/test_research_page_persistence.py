import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company


def page():
    return {
        "purpose": "reserve_transparency",
        "source_url": "https://issuer.example/transparency/reserves",
        "page_title": "Reserve Transparency",
        "text": "The issuer publishes reserve transparency information for its assets.",
        "retrieved_at": "2026-12-23T09:30:00+00:00",
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
    }


def test_research_pages_persist_idempotently_without_becoming_qualification_evidence(tmp_path):
    database = tmp_path / "research.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Issuer", "https://issuer.example")
    repo.save_company(company, actor="test")

    assert repo.save_research_page_observations(company.company_id, [page()]) == 1
    assert repo.save_research_page_observations(company.company_id, [page()]) == 0

    stored = repo.list_research_page_observations(company.company_id)
    assert len(stored) == 1
    assert stored[0]["purpose"] == "reserve_transparency"
    assert stored[0]["review_status"] == "UNREVIEWED"
    assert stored[0]["qualification_effect"] == "NONE"
    assert stored[0]["observation"]["source_url"] == page()["source_url"]

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM research_page_observations").fetchone()[0] == 1
    events = repo.list_audit_events(company.company_id)
    assert [event["action"] for event in events].count("first_party_research_page_saved") == 1


@pytest.mark.parametrize("changes", [
    {"review_status": "REVIEWED"},
    {"qualification_effect": "QUALIFIED"},
    {"source_url": "https://issuer.example:8443/report"},
    {"source_url": "https://user:pass@issuer.example/report"},
    {"purpose": "leadership"},
    {"retrieved_at": "2026-12-23T09:30:00"},
    {"text": ""},
])
def test_research_page_storage_rejects_invalid_or_promoted_observations(tmp_path, changes):
    repo = SQLiteRepository(tmp_path / "invalid.sqlite3")
    company = Company("Example Issuer", "https://issuer.example")
    repo.save_company(company, actor="test")
    observation = {**page(), **changes}
    with pytest.raises(ValueError):
        repo.save_research_page_observations(company.company_id, [observation])


def test_research_page_storage_requires_existing_company(tmp_path):
    repo = SQLiteRepository(tmp_path / "missing.sqlite3")
    with pytest.raises(KeyError):
        repo.save_research_page_observations("missing", [page()])
