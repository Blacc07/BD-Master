import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from bd_master import __main__ as cli
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.qualification.first_party_verification import verify_first_party_page


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def _setup(tmp_path, *, pipeline="market_making_hft", text=None, title=None, database_name="review.sqlite3", retrieved_days=1):
    repository = SQLiteRepository(tmp_path / database_name)
    if pipeline == "market_making_hft":
        registered = Company("Example Market Makers", "https://example.com")
        text = text or "Example Market Makers provides liquidity and serves institutional clients."
        title = title or "Example Market Makers"
    else:
        registered = Company("Example Pay", "https://pay.example")
        text = text or "Example Pay is a crypto payment gateway for merchants and business customers."
        title = title or "Example Pay"
    repository.save_company(registered)
    observation = {
        "source_url": registered.website + "/about",
        "page_title": title,
        "text": text,
        "retrieved_at": (NOW - timedelta(days=retrieved_days)).isoformat(),
    }
    result = verify_first_party_page(
        {"company_id": registered.company_id, "name": registered.name, "website": registered.website},
        observation, pipeline, as_of=NOW,
    )
    assessment_id = repository.save_first_party_verification(
        registered.company_id, result, actor="first-party-verifier",
    )
    return repository, registered, assessment_id, result


def test_analyst_approval_promotes_all_verified_hft_claims_atomically(tmp_path):
    repository, registered, assessment_id, assessment = _setup(tmp_path)
    result = repository.review_first_party_verification(
        registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
        source_identity_confirmed=True, claim_attribution_confirmed=True,
        notes="Official page, company identity and each claim checked.",
    )
    assert result["decision"] == "APPROVE_AS_EVIDENCE"
    assert result["evidence_count"] == len(assessment["verified_claims"]) == 3
    evidence = repository.list_pipeline_evidence(registered.company_id, "market_making_hft")
    assert {item["claim"] for item in evidence} == {
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
    }
    records = repository.list_first_party_verifications(registered.company_id)
    assert records[0]["review_decision"] == "APPROVE_AS_EVIDENCE"
    assert records[0]["evidence_count"] == 3
    assert records[0]["reviewer"] == "analyst-1"
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] is False
    with sqlite3.connect(repository.database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action='first_party_verification_reviewed'"
        ).fetchone()[0] == 1


def test_analyst_approval_promotes_only_crypto_payment_claims_to_crypto_pipeline(tmp_path):
    repository, registered, assessment_id, assessment = _setup(
        tmp_path, pipeline="crypto_payments",
    )
    result = repository.review_first_party_verification(
        registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
        source_identity_confirmed=True, claim_attribution_confirmed=True,
    )
    assert result["evidence_count"] == len(assessment["verified_claims"])
    evidence = repository.list_pipeline_evidence(registered.company_id, "crypto_payments")
    claims = {item["claim"] for item in evidence}
    assert "crypto_payment_product_or_infrastructure" in claims
    assert "business_customer_or_merchant_focus" in claims
    assert "company_identity_and_first_party_presence" in claims
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []


def test_approval_requires_both_source_identity_and_claim_attribution_attestations(tmp_path):
    repository, registered, assessment_id, _ = _setup(tmp_path)
    with pytest.raises(ValueError, match="official source and exact company identity"):
        repository.review_first_party_verification(
            registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_attribution_confirmed=True,
        )
    with pytest.raises(ValueError, match="every selected claim"):
        repository.review_first_party_verification(
            registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            source_identity_confirmed=True,
        )
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []


def test_unverified_or_stale_first_party_assessments_cannot_be_approved(tmp_path):
    repository, registered, assessment_id, _ = _setup(
        tmp_path, text="A different firm provides liquidity.", title="Liquidity services",
    )
    with pytest.raises(ValueError, match="Only verified"):
        repository.review_first_party_verification(
            registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            source_identity_confirmed=True, claim_attribution_confirmed=True,
        )
    repository2, registered2, assessment_id2, _ = _setup(
        tmp_path, text="Example Market Makers provides liquidity.",
        database_name="stale.sqlite3", retrieved_days=91,
    )
    with pytest.raises(ValueError, match="Only verified"):
        repository2.review_first_party_verification(
            registered2.company_id, assessment_id2, "APPROVE_AS_EVIDENCE", "analyst-1",
            source_identity_confirmed=True, claim_attribution_confirmed=True,
        )


def test_rejection_is_audited_immutable_and_creates_no_evidence(tmp_path):
    repository, registered, assessment_id, _ = _setup(tmp_path)
    result = repository.review_first_party_verification(
        registered.company_id, assessment_id, "REJECT", "analyst-2",
        notes="Claims need further corroboration.",
    )
    assert result["decision"] == "REJECT"
    assert result["evidence_count"] == 0
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []
    with pytest.raises(ValueError, match="already has an immutable review"):
        repository.review_first_party_verification(
            registered.company_id, assessment_id, "REJECT", "analyst-3",
        )
    with sqlite3.connect(repository.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE first_party_verification_reviews SET notes='tampered' WHERE assessment_id=?",
                (assessment_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "DELETE FROM first_party_verification_reviews WHERE assessment_id=?",
                (assessment_id,),
            )


def test_review_cli_approves_first_party_assessment_and_lists_separate_decision(tmp_path, capsys, monkeypatch):
    database = tmp_path / "cli.sqlite3"
    repository = SQLiteRepository(database)
    registered = Company("Example Market Makers", "https://example.com")
    repository.save_company(registered)
    assessment = verify_first_party_page(
        {"company_id": registered.company_id, "name": registered.name, "website": registered.website},
        {
            "source_url": "https://example.com/about",
            "page_title": registered.name,
            "text": "Example Market Makers provides liquidity.",
            "retrieved_at": (NOW - timedelta(days=1)).isoformat(),
        },
        "market_making_hft", as_of=NOW,
    )
    assessment_id = repository.save_first_party_verification(registered.company_id, assessment)
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst-cli")
    cli.main([
        "review-first-party-verification", registered.company_id, str(assessment_id),
        "--decision", "APPROVE_AS_EVIDENCE", "--reviewer", "analyst-cli",
        "--confirm-source-identity", "--confirm-claim-attribution",
        "--notes", "Reviewed official source.", "--db", str(database),
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == "APPROVE_AS_EVIDENCE"
    assert result["evidence_count"] == 2
    assert repository.list_first_party_verifications(registered.company_id)[0]["review_decision"] == "APPROVE_AS_EVIDENCE"


def test_parser_exposes_first_party_verification_review_command():
    parser = cli.build_parser()
    args = parser.parse_args([
        "review-first-party-verification", "company-1", "4",
        "--decision", "APPROVE_AS_EVIDENCE", "--reviewer", "analyst",
        "--confirm-source-identity", "--confirm-claim-attribution",
    ])
    assert args.command == "review-first-party-verification"
    assert args.assessment_id == 4
    assert args.confirm_claim_attribution is True


def test_review_rejects_forged_old_timestamp_even_when_assessment_status_claims_verified(tmp_path):
    repository = SQLiteRepository(tmp_path / "forged-stale.sqlite3")
    registered = Company("Example Market Makers", "https://example.com")
    repository.save_company(registered)
    assessment = verify_first_party_page(
        {"company_id": registered.company_id, "name": registered.name, "website": registered.website},
        {
            "source_url": "https://example.com/about",
            "page_title": registered.name,
            "text": "Example Market Makers provides liquidity.",
            "retrieved_at": (NOW - timedelta(days=1)).isoformat(),
        },
        "market_making_hft", as_of=NOW,
    )
    old_timestamp = (NOW - timedelta(days=91)).isoformat()
    assessment["retrieved_at"] = old_timestamp
    for claim in assessment["verified_claims"]:
        claim["observed_at"] = old_timestamp
    assessment_id = repository.save_first_party_verification(
        registered.company_id, assessment, actor="test-forged-assessment",
    )
    with pytest.raises(ValueError, match="90-day evidence freshness"):
        repository.review_first_party_verification(
            registered.company_id, assessment_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            source_identity_confirmed=True, claim_attribution_confirmed=True,
        )
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []
