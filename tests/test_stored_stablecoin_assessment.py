import json

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.stablecoin_assessment import assess_candidate


TOKEN = "0x" + "1" * 40


def observation(purpose, url, title, text):
    return {
        "purpose": purpose,
        "source_url": url,
        "page_title": title,
        "text": text,
        "retrieved_at": "2026-12-22T10:00:00+00:00",
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
    }


def setup_repo(tmp_path):
    repo = SQLiteRepository(tmp_path / "assessment.sqlite3")
    company = Company("Example Issuer", "https://issuer.example")
    repo.save_company(company, actor="test")
    issuer = observation(
        "issuer_asset_registry", "https://issuer.example/assets", "Asset Registry",
        f"Example USD stablecoin is issued on chain 1 at token contract {TOKEN}; "
        "this page lists the supported asset and its contract reference.",
    )
    redemption = observation(
        "redemption", "https://issuer.example/legal/redemption", "Redemption Terms",
        "Example Issuer publishes Example USD redemption terms. Holders may redeem "
        "eligible tokens subject to the published conditions and procedures.",
    )
    repo.save_research_page_observations(company.company_id, [issuer, redemption])
    rows = repo.list_research_page_observations(company.company_id)
    ids = {row["purpose"]: row["observation_id"] for row in rows}
    return repo, company, ids


def test_assesses_stored_issuer_and_redemption_pages_without_qualifying(tmp_path):
    repo, company, ids = setup_repo(tmp_path)
    result = assess_candidate(str(tmp_path / "assessment.sqlite3"), {
        "company_id": company.company_id,
        "asset_name": "Example USD",
        "chain_id": "1",
        "token_contract": TOKEN,
        "issuer_page_id": ids["issuer_asset_registry"],
        "redemption_page_id": ids["redemption"],
        "assessed_at": "2026-12-23T10:00:00+00:00",
    })
    assert result["record_type"] == "STORED_STABLECOIN_PAGE_ASSESSMENT_CANDIDATE"
    assert result["assessment"]["assessment_status"] == "INCOMPLETE_OR_STALE"
    assert result["assessment"]["stablecoin_status_verified"] is False
    assert result["qualification_usable"] is False
    assert result["persisted"] is False
    assert result["source_observation_ids"]["issuer"] == ids["issuer_asset_registry"]
    # The assessment command must not add anything to qualification evidence.
    with repo._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0


def test_rejects_observation_from_wrong_category(tmp_path):
    repo, company, ids = setup_repo(tmp_path)
    with pytest.raises(ValueError, match="expected 'issuer_asset_registry'"):
        assess_candidate(str(tmp_path / "assessment.sqlite3"), {
            "company_id": company.company_id,
            "asset_name": "Example USD",
            "chain_id": "1",
            "token_contract": TOKEN,
            "issuer_page_id": ids["redemption"],
        })


def test_rejects_cross_company_observation_id(tmp_path):
    repo, company, ids = setup_repo(tmp_path)
    other = Company("Other Issuer", "https://other.example")
    repo.save_company(other, actor="test")
    with pytest.raises(KeyError):
        assess_candidate(str(tmp_path / "assessment.sqlite3"), {
            "company_id": other.company_id,
            "asset_name": "Example USD",
            "chain_id": "1",
            "token_contract": TOKEN,
            "issuer_page_id": ids["issuer_asset_registry"],
        })


def test_rejects_reserve_page_until_independent_source_workflow_exists(tmp_path):
    repo, company, ids = setup_repo(tmp_path)
    with pytest.raises(ValueError, match="Independent reserve reports"):
        assess_candidate(str(tmp_path / "assessment.sqlite3"), {
            "company_id": company.company_id,
            "asset_name": "Example USD",
            "chain_id": "1",
            "token_contract": TOKEN,
            "issuer_page_id": ids["issuer_asset_registry"],
            "reserve_page_id": 123,
        })
