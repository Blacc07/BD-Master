"""Command-line entry point for free public token discovery.

Run with: python -m bd_master.token_discovery_cli
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import stat
from pathlib import Path

from bd_master.sources.token_discovery import PublicTokenDiscovery
from bd_master.research.token_company_attribution import (
    attach_token_company_attributions,
    research_first_party_token_company_attributions,
)
from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.company_prospect_report import build_company_prospect_report
from bd_master.research.priority_chain_dex import PriorityChainDexResearch
from bd_master.research.market_gap_signals import detect_market_gap_signals


def write_json_output(path: str | Path, rendered: str, *, overwrite: bool = False) -> Path:
    """Write a report without following symlinks or replacing files implicitly."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ValueError("Refusing to write token-discovery output through a symbolic link")
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= os.O_TRUNC if overwrite else os.O_EXCL
    descriptor = os.open(destination, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Token-discovery output must be a regular file")
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(rendered.rstrip("\n") + "\n")
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return destination



def derive_company_attribution_seeds(candidates: list[dict], *, max_seeds: int = 100) -> list[dict]:
    """Create cautious attribution hypotheses from discovered token metadata.

    A token/project name is only a search seed, never a company identity claim.
    The attribution researcher still requires exact chain/address plus explicit
    company-role language on the candidate website's first-party pages.
    """
    if isinstance(max_seeds, bool) or not isinstance(max_seeds, int) or not 1 <= max_seeds <= 500:
        raise ValueError("max_seeds must be between 1 and 500")
    seeds, seen = [], set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        name = candidate.get("token_name")
        chain = candidate.get("chain_id")
        address = candidate.get("token_address")
        # Never treat a discovery-platform token URL as the project website.
        # Only use an explicit website link carried in the source metadata.
        website = None
        for link in candidate.get("links", []):
            if isinstance(link, dict) and isinstance(link.get("type"), str) and link["type"].casefold() in {"website", "web"}:
                website = link.get("url")
                break
        if not all(isinstance(value, str) and value.strip() for value in (name, chain, address, website)):
            continue
        key = (name.strip().casefold(), website.strip().casefold(), chain.strip().casefold(), address.strip().casefold())
        if key in seen:
            continue
        seen.add(key)
        seeds.append({
            "company_name": name.strip(),
            "official_website": website.strip(),
            "chain_id": chain.strip().lower(),
            "token_address": address.strip(),
            "seed_basis": "TOKEN_PROJECT_METADATA_HYPOTHESIS_NOT_COMPANY_IDENTITY",
        })
        if len(seeds) >= max_seeds:
            break
    return seeds



def write_company_prospects_csv(
    path: str | Path, company_report: dict, *, overwrite: bool = False
) -> Path:
    """Export the attributed company view as a spreadsheet-friendly CSV."""
    fields = [
        "company_name", "official_website", "company_prospect_status",
        "company_identity_status", "identity_candidate_id", "domain_candidate_id", "candidate_domain", "source_pipeline",
        "identity_evidence", "priority_score", "priority_score_basis", "priority_band", "market_gap_research_candidate_count",
        "human_review_required", "service_research_priority_score", "service_research_priority_band",
        "activity_based_service_fit_candidate", "service_provider_or_competitor_candidate",
        "hft_activity_observed", "market_making_activity_observed", "market_quality_concern_observed",
        "payment_platform_activity_observed", "crypto_payment_support_not_observed_in_reviewed_pages",
        "service_opportunity_research", "business_weaknesses", "market_gap_evidence",
        "matched_service_opportunities", "contact_channels", "attribution_evidence",
        "crypto_payment_research", "decision_maker_found", "qualification_effect",
        "qualification_usable", "outreach_sent",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for company in company_report.get("companies", []):
        if not isinstance(company, dict):
            continue
        row = dict(company)
        for key in ("business_weaknesses", "market_gap_evidence",
                    "matched_service_opportunities", "contact_channels",
                    "attribution_evidence", "crypto_payment_research",
                    "service_opportunity_research", "identity_evidence"):
            row[key] = json.dumps(row.get(key, []), ensure_ascii=False)
        writer.writerow(row)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ValueError("Refusing to write company-prospect CSV through a symbolic link")
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= os.O_TRUNC if overwrite else os.O_EXCL
    descriptor = os.open(destination, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Company-prospect CSV output must be a regular file")
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            descriptor = -1
            stream.write(output.getvalue())
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return destination

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Discover public token profiles, boosts, DEX pairs and new pools"
    )
    parser.add_argument(
        "--query", action="append", default=[],
        help="DEX Screener pair-search query; repeat to run multiple searches",
    )
    parser.add_argument(
        "--gecko-pages", type=int, default=0,
        help="GeckoTerminal new-pool pages to fetch (0 disables; 1–10 opt-in)",
    )
    parser.add_argument(
        "--max-attribution-seeds", type=int, default=20,
        help="Maximum token-derived company attribution hypotheses (1–100)",
    )
    parser.add_argument("--max-dex-market-candidates", type=int, default=20,
                        help="Maximum exact-address DEX pair lookups (1–50)")
    parser.add_argument("--skip-dex-market-research", action="store_true",
                        help="Skip exact-address DEX pool metric research")
    parser.add_argument("--enable-cmc-api", action="store_true",
                        help="Explicitly opt in to CMC Basic API; requires CMC_API_KEY and terms review")
    parser.add_argument("--enable-dextools-api", action="store_true",
                        help="Explicitly opt in to DEXTools API; requires DEXTOOLS_API_KEY and terms review")
    parser.add_argument(
        "--cex-orderbooks", action="store_true",
        help="Collect public Binance and Coinbase spot order-book snapshots for discovered token symbols",
    )
    parser.add_argument(
        "--cex-slippage-trade-notional-quote",
        type=float,
        help="Optional explicit quote-currency trade notional for visible-book slippage estimates",
    )
    parser.add_argument(
        "--attribution-evidence",
        help="Optional JSON array of first-party token/company attribution evidence records",
    )
    parser.add_argument(
        "--company-seeds",
        help="Optional JSON array of company_name, official_website, chain_id and token_address seeds for official-domain attribution research",
    )
    parser.add_argument(
        "--company-contacts", action="store_true",
        help="Research public company contact channels for verified token/company attributions",
    )
    parser.add_argument(
        "--output", help="Optional JSON output path; existing files are never replaced by default",
    )
    parser.add_argument(
        "--company-prospects-csv",
        help="Optional CSV export path for evidence-attributed company prospects and public contact channels",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="Allow replacing the exact --output file",
    )
    parser.add_argument(
        "--fail-on-source-error", action="store_true",
        help="Exit non-zero when any configured discovery source is unavailable",
    )
    return parser


def attach_dex_market_research(candidates: list[dict], market_report: dict) -> int:
    """Attach venue-level pool metrics separately from aggregate market volume."""
    by_identity = {
        (row.get("chain_id"), row.get("token_address")): row
        for row in market_report.get("candidates", [])
        if isinstance(row, dict)
    }
    attached = 0
    for candidate in candidates:
        row = by_identity.get((candidate.get("chain_id"), candidate.get("token_address")))
        if row is None:
            continue
        candidate["dex_market_research"] = row
        pair = row.get("primary_pair")
        if row.get("status") != "OBSERVED" or not isinstance(pair, dict):
            continue
        observations = candidate.setdefault("market_observations", {})
        if not isinstance(observations, dict):
            observations = {}
            candidate["market_observations"] = observations
        observations["dex_pool_liquidity_usd"] = pair.get("liquidity_usd")
        observations["dex_pool_volume_24h_usd"] = pair.get("volume_24h_usd")
        observations["dex_pool_source_url"] = pair.get("pair_url") or row.get("source_url")
        observations["dex_pool_pair_address"] = pair.get("pair_address")
        observations["dex_pool_dex_id"] = pair.get("dex_id")
        candidate["market_gap_assessment"] = detect_market_gap_signals(
            candidate, observed_at=row.get("observed_at"),
        )
        attached += 1
    return attached


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 0 <= args.gecko_pages <= 10:
        parser.error("--gecko-pages must be between 0 and 10")
    if not 1 <= args.max_attribution_seeds <= 100:
        parser.error("--max-attribution-seeds must be between 1 and 100")
    if not 1 <= args.max_dex_market_candidates <= 50:
        parser.error("--max-dex-market-candidates must be between 1 and 50")
    batch = PublicTokenDiscovery().discover(
        search_queries=tuple(args.query),
        gecko_pages=args.gecko_pages,
        enable_cmc_api=args.enable_cmc_api,
        enable_dextools_api=args.enable_dextools_api,
    )
    dex_market_research = None
    dex_market_candidates_enriched = 0
    if not args.skip_dex_market_research:
        dex_market_research = PriorityChainDexResearch().research_candidate_market_data(
            batch.candidates, max_candidates=args.max_dex_market_candidates,
        )
        dex_market_candidates_enriched = attach_dex_market_research(
            batch.candidates, dex_market_research,
        )
    cex_report = None
    cex_attached = 0
    if args.cex_orderbooks:
        symbols = [item.get("token_symbol") for item in batch.candidates if isinstance(item.get("token_symbol"), str)]
        discovery = PublicTokenDiscovery()
        cex_report = discovery.cex_orderbook_research(
            symbols,
            max_symbols=20,
            slippage_trade_notional_quote=args.cex_slippage_trade_notional_quote,
        )
        cex_attached = discovery.attach_cex_orderbook_research(
            batch.candidates, cex_report, observed_at=batch.observed_at
        )
    attribution_report = {
        "evidence_records_received": 0,
        "attributions_attached": 0,
        "evidence_records_rejected": [],
        "company_attribution_verified_count": 0,
        "qualification_effect": "NONE",
    }
    attach_token_company_attributions(batch.candidates, [])
    attribution_research_report = None
    attribution_seed_mode = "DISABLED"
    company_seeds = []
    if args.company_seeds:
        try:
            company_seeds = json.loads(
                Path(args.company_seeds).read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            parser.error(f"Cannot read --company-seeds JSON: {type(exc).__name__}")
        if not isinstance(company_seeds, list):
            parser.error("--company-seeds must contain a JSON array")
        attribution_seed_mode = "USER_SUPPLIED"
    else:
        company_seeds = derive_company_attribution_seeds(
            batch.candidates, max_seeds=args.max_attribution_seeds,
        )
        attribution_seed_mode = "AUTOMATIC_TOKEN_METADATA_HYPOTHESES"
    if company_seeds:
        attribution_research_report = research_first_party_token_company_attributions(
            batch.candidates, company_seeds, max_pages_per_company=3,
        )
        attribution_report = attribution_research_report["attachment"]
    if args.attribution_evidence:
        evidence_path = Path(args.attribution_evidence)
        try:
            evidence_records = json.loads(evidence_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            parser.error(f"Cannot read --attribution-evidence JSON: {type(exc).__name__}")
        if not isinstance(evidence_records, list):
            parser.error("--attribution-evidence must contain a JSON array")
        attribution_report = attach_token_company_attributions(
            batch.candidates, evidence_records
        )

    company_contact_reports = []
    if args.company_contacts:
        seen_companies = set()
        for candidate in batch.candidates:
            attribution = candidate.get("company_attribution", {})
            if attribution.get("attribution_status") != "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP":
                continue
            company_name = attribution["company_name"]
            official_website = attribution["official_website"]
            key = (company_name.casefold(), official_website.casefold())
            if key in seen_companies:
                continue
            seen_companies.add(key)
            company_contact_reports.append(
                discover_company_contact_channels(
                    official_website=official_website,
                    company_name=company_name,
                    max_pages=3,
                )
            )

    candidates = sorted(
        batch.candidates,
        key=lambda item: (
            item.get("market_gap_assessment", {}).get("automated_prospect_decision", {}).get("status") == "MARKET_GAP_RESEARCH_CANDIDATE",
            item.get("market_gap_assessment", {}).get("automated_prospect_decision", {}).get("priority_score", 0),
        ),
        reverse=True,
    )
    decisions = [
        item.get("market_gap_assessment", {}).get("automated_prospect_decision", {})
        for item in candidates
    ]
    market_gap_candidates = [item for item in decisions if item.get("status") == "MARKET_GAP_RESEARCH_CANDIDATE"]
    company_prospect_report = build_company_prospect_report(batch.candidates, company_contact_reports)
    report = {
        "observed_at": batch.observed_at,
        "candidate_count": len(candidates),
        "market_gap_research_candidate_count": len(market_gap_candidates),
        "priority_band_counts": {
            band: sum(1 for item in market_gap_candidates if item.get("priority_band") == band)
            for band in ("HIGH", "MEDIUM", "LOW")
        },
        "source_status": batch.source_status,
        "cex_orderbook_research": cex_report,
        "dex_market_research": dex_market_research,
        "dex_market_candidates_enriched": dex_market_candidates_enriched,
        "token_company_attribution": attribution_report,
        "token_company_attribution_research": attribution_research_report,
        "company_attribution_seed_discovery": {
            "mode": attribution_seed_mode,
            "seed_count": len(company_seeds),
            "seed_basis_is_company_identity": False,
            "identity_requires_first_party_exact_address_and_role_evidence": True,
        },
        "company_contact_research": company_contact_reports,
        "company_prospects": company_prospect_report,
        "cex_candidates_enriched": cex_attached,
        "candidates": candidates,
        "safety": {
            "read_only": True,
            "paid_services_required": False,
            "qualification_usable": False,
            "geckoterminal_enabled": args.gecko_pages > 0,
            "coinmarketcap_api_enabled": bool(args.enable_cmc_api),
            "dextools_api_enabled": bool(args.enable_dextools_api),
            "dex_market_research_enabled": dex_market_research is not None,
            "dex_market_research_max_candidates": args.max_dex_market_candidates,
            "market_gap_prospect_qualification_automatic": False,
            "human_review_required": True,
            "company_identity_verified": attribution_report.get("company_attribution_verified_count", 0) > 0,
            "automatic_company_seed_discovery": True,
            "service_fit_verified": False,
            "database_mutations": False,
            "outreach_sent": False,
        },
    }
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.company_prospects_csv:
        csv_path = write_company_prospects_csv(
            args.company_prospects_csv, company_prospect_report, overwrite=args.overwrite,
        )
        report["company_prospects_csv"] = str(csv_path)
        rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        destination = write_json_output(args.output, rendered, overwrite=args.overwrite)
        print(json.dumps({"output": str(destination), "candidate_count": len(batch.candidates)}))
    else:
        print(rendered)
    failed = (
        any(row.get("status") == "UNAVAILABLE" for row in batch.source_status.values())
        or bool(dex_market_research and dex_market_research.get("source_failures"))
    )
    return 2 if args.fail_on_source_error and failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
