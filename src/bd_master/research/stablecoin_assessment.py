"""Build a non-qualifying stablecoin evidence assessment from stored page observations.

Input JSON must supply exact token identity and observation IDs. This command never
promotes page observations into qualification evidence or changes a company score.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from bd_master.database.repository import SQLiteRepository
from bd_master.sources.stablecoin_page_evidence import assess_stablecoin_page_observations


def _optional_page(repo, company_id: str, observation_id, expected_purpose: str):
    if observation_id is None:
        return None
    if not isinstance(observation_id, int) or isinstance(observation_id, bool) or observation_id <= 0:
        raise ValueError(f"{expected_purpose}_page_id must be a positive integer")
    record = repo.get_research_page_observation(company_id, observation_id)
    if record["purpose"] != expected_purpose:
        raise ValueError(
            f"Observation {observation_id} has purpose {record['purpose']!r}, "
            f"expected {expected_purpose!r}"
        )
    if record["review_status"] != "UNREVIEWED" or record["qualification_effect"] != "NONE":
        raise ValueError("Only unreviewed, non-qualifying research observations may be assessed")
    return record["observation"]


def assess_candidate(database: str, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Assessment input must be a JSON object")
    company_id = payload.get("company_id")
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("Assessment input requires company_id")
    asset_name = payload.get("asset_name")
    chain_id = payload.get("chain_id")
    token_contract = payload.get("token_contract")
    if not all(isinstance(value, str) and value.strip()
               for value in (asset_name, chain_id, token_contract)):
        raise ValueError("Exact asset_name, chain_id and token_contract strings are required")
    issuer_page_id = payload.get("issuer_page_id")
    if not isinstance(issuer_page_id, int) or isinstance(issuer_page_id, bool) or issuer_page_id <= 0:
        raise ValueError("issuer_page_id must be a positive integer")

    repo = SQLiteRepository(database)
    company = repo.get_company(company_id)
    issuer_page = _optional_page(repo, company_id, issuer_page_id, "issuer_asset_registry")
    reserve_page = _optional_page(
        repo, company_id, payload.get("reserve_page_id"), "reserve_transparency"
    )
    redemption_page = _optional_page(
        repo, company_id, payload.get("redemption_page_id"), "redemption"
    )

    provider_name = payload.get("provider_name")
    published_at = payload.get("reserve_published_at")
    period_end = payload.get("reserve_period_end")
    if reserve_page is not None and not all(
        isinstance(value, str) and value.strip()
        for value in (provider_name, published_at, period_end)
    ):
        raise ValueError(
            "When reserve_page_id is supplied, provider_name, reserve_published_at, "
            "and reserve_period_end must be supplied explicitly"
        )

    assessed_at = payload.get("assessed_at")
    if assessed_at is None:
        assessed_at = datetime.now(timezone.utc).isoformat()
    if not isinstance(assessed_at, str):
        raise ValueError("assessed_at must be an ISO-8601 string")
    try:
        timestamp = datetime.fromisoformat(assessed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("assessed_at must be ISO-8601") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("assessed_at must include a timezone")

    result = assess_stablecoin_page_observations(
        issuer_name=company["name"],
        official_site_url=company["website"],
        asset_name=asset_name,
        chain_id=chain_id,
        token_contract=token_contract,
        issuer_page=issuer_page,
        reserve_page=reserve_page,
        redemption_page=redemption_page,
        provider_name=provider_name,
        reserve_published_at=published_at,
        reserve_period_end=period_end,
        assessed_at=timestamp.isoformat(),
    )
    return {
        "record_type": "STORED_STABLECOIN_PAGE_ASSESSMENT_CANDIDATE",
        "company_id": company_id,
        "company_name": company["name"],
        "asset_name": asset_name,
        "chain_id": chain_id,
        "token_contract": token_contract,
        "source_observation_ids": {
            "issuer": issuer_page_id,
            "reserve": payload.get("reserve_page_id"),
            "redemption": payload.get("redemption_page_id"),
        },
        "assessment": result,
        "persisted": False,
        "qualification_usable": False,
        "warnings": [
            "The exact token identity and any reserve provider/report dates are caller-supplied.",
            "The assessment is based on unreviewed page text and does not authenticate documents or issuers.",
            "No stablecoin backing, solvency, redemption right, payment activity or company ownership is proven.",
            "This output is not written to qualification evidence and cannot change opportunity scores.",
        ],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Assess stored issuer/reserve/redemption pages without qualifying a company"
    )
    parser.add_argument("input", help="JSON file containing exact token identity and stored page IDs")
    parser.add_argument("--db", default="bd_master.sqlite3")
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    print(json.dumps(assess_candidate(args.db, payload), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
