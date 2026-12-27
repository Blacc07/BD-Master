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
