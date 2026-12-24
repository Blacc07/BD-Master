from datetime import datetime, timezone
import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company


def _verification(company_id, **overrides):
    source_url = "https://example.com/markets"
    observed_at = datetime.now(timezone.utc).isoformat()
    result = {
        "status": "SOURCE_AND_IDENTITY_VERIFIED",
        "company_id": company_id,
        "pipeline": "market_making_hft",
        "source_url": source_url,
        "retrieved_at": observed_at,
        "verified_claims": [
            {
                "claim": "company_identity_and_first_party_presence",
                "source_name": "Recorded company first-party website",
                "source_url": source_url,
                "observed_at": observed_at,
                "excerpt": "Example Markets",
                "source_reliability": 0.75,
                "verification_basis": "Exact recorded company name on recorded official HTTPS domain",
            },
            {
                "claim": "market_making_or_hft_activity",
                "source_name": "Recorded company first-party website",
                "source_url": source_url,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "excerpt": "Example Markets provides market making services.",
                "source_reliability": 0.75,
                "verification_basis": "Explicit non-negated first-party wording; claim remains a company disclosure",
            },
        ],
        "commercial_metrics": {},
        "qualification_usable": False,
    }
    result.update(overrides)
    return result


def test_first_party_verification_persists_idempotently_as_non_qualifying_audit(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party-audit.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    result = _verification(company.company_id)

    first_id = repo.save_first_party_verification(company.company_id, result, actor="cycle")
    second_id = repo.save_first_party_verification(company.company_id, result, actor="cycle")

    assert first_id > 0
    assert second_id == first_id
    records = repo.list_first_party_verifications(company.company_id, "market_making_hft")
    assert len(records) == 1
    assert records[0]["assessment_status"] == "SOURCE_AND_IDENTITY_VERIFIED"
    assert records[0]["verified_claim_count"] == 2
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] is False
    assert records[0]["assessment"]["commercial_metrics"] == {}
    events = repo.list_audit_events(company.company_id)
    assert sum(event["action"] == "first_party_verification_saved" for event in events) == 1


def test_first_party_verification_rejects_external_domain_and_unreviewed_promotion(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party-guard.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)

    external = _verification(
        company.company_id, source_url="https://not-example.net/page",
    )
    for claim in external["verified_claims"]:
        claim["source_url"] = external["source_url"]
    with pytest.raises(ValueError, match="recorded official domain"):
        repo.save_first_party_verification(company.company_id, external)

    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_first_party_verification(
            company.company_id,
            _verification(company.company_id, qualification_usable=True),
        )

    with pytest.raises(ValueError, match="commercial metrics"):
        repo.save_first_party_verification(
            company.company_id,
            _verification(company.company_id, commercial_metrics={"monthly_volume": 80}),
        )


def test_first_party_verification_rejects_claim_source_mismatch_and_unknown_company(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party-claims.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    result = _verification(company.company_id)
    result["verified_claims"][0]["source_url"] = "https://other.example.net/page"

    with pytest.raises(ValueError, match="exact assessed source URL"):
        repo.save_first_party_verification(company.company_id, result)

    with pytest.raises(KeyError, match="Unknown company"):
        repo.save_first_party_verification("missing-company", _verification("missing-company"))


def test_first_party_verification_cli_lists_audit_records_without_qualification(monkeypatch, capsys):
    import argparse
    from bd_master import __main__ as cli

    class FakeRepository:
        def list_first_party_verifications(self, company_id, pipeline):
            assert company_id == "company-1"
            assert pipeline == "market_making_hft"
            return [{
                "assessment_id": 1,
                "company_id": company_id,
                "pipeline": pipeline,
                "review_status": "UNREVIEWED",
                "qualification_usable": False,
            }]

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    cli.main([
        "first-party-verifications", "company-1",
        "--pipeline", "market_making_hft", "--db", "test.sqlite3",
    ])
    import json
    output = json.loads(capsys.readouterr().out)
    assert output["count"] == 1
    assert output["qualification_usable"] is False
    assert output["assessments"][0]["review_status"] == "UNREVIEWED"


def test_first_party_verification_assessments_are_append_only_at_database_level(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party-immutable.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)
    assessment_id = repo.save_first_party_verification(
        company.company_id, _verification(company.company_id),
    )

    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="assessments are immutable"):
            connection.execute(
                "UPDATE first_party_verification_assessments SET assessment_status='STALE' WHERE assessment_id=?",
                (assessment_id,),
            )
        with pytest.raises(Exception, match="assessments are immutable"):
            connection.execute(
                "DELETE FROM first_party_verification_assessments WHERE assessment_id=?",
                (assessment_id,),
            )

    records = repo.list_first_party_verifications(company.company_id)
    assert len(records) == 1
    assert records[0]["assessment_status"] == "SOURCE_AND_IDENTITY_VERIFIED"
    assert records[0]["qualification_usable"] is False


def test_first_party_verification_rejects_forged_reliability_and_provenance(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party-provenance.sqlite3")
    company = Company("Example Markets", "https://example.com")
    repo.save_company(company)

    forged_reliability = _verification(company.company_id)
    forged_reliability["verified_claims"][1]["source_reliability"] = 1.0
    with pytest.raises(ValueError, match="configured verifier value"):
        repo.save_first_party_verification(company.company_id, forged_reliability)

    forged_basis = _verification(company.company_id)
    forged_basis["verified_claims"][1]["verification_basis"] = "Independently verified by third parties"
    with pytest.raises(ValueError, match="verification basis"):
        repo.save_first_party_verification(company.company_id, forged_basis)
