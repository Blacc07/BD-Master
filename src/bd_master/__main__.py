"""Command-line tools for discovery and human review."""
import argparse
import contextlib
from decimal import Decimal
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace
from pathlib import Path

from bd_master.database.repository import SQLiteRepository
from bd_master.database.audit_sink import deliver_audit_outbox_batch
from bd_master.database.offsite import download_verified_backup_from_s3, upload_encrypted_backup_to_s3, verify_s3_backup_bucket_protection
from bd_master.database.backup import backup_database, backup_database_encrypted, restore_database_encrypted, verify_database, plan_backup_retention
from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.discovery.web_search import discover_web_signals
from bd_master.exports.signal_export import export_signals
from bd_master.exports.submission_export import export_submissions, export_submissions_jsonl
from bd_master.exports.prospect_dossier_export import export_prospect_dossiers
from bd_master.models import Contact, Evidence, Pipeline
from bd_master.research.first_party import inspect_first_party_page, discover_first_party_research_links
from bd_master.research.people_discovery import discover_public_people
from bd_master.research.people_discovery import discover_company_people
from bd_master.research.github_ecosystem import discover_github_ecosystem
from bd_master.research.company_prospect_report import build_company_prospect_report
from bd_master.research.company_payment_prospecting import research_company_payment_opportunities
from bd_master.research.registered_company_opportunities import (
    build_registered_company_prospect_report, build_discovered_domain_prospect_report,
    research_unreviewed_domain_candidates,
)
from bd_master.qualification.decision import evaluate_candidate
from bd_master.qualification.automated_analyst import (
    ANALYST_PRINCIPAL, authenticate_automated_analyst, sign_automated_decision,
)
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
from bd_master.qualification.readiness import qualification_readiness
from bd_master.qualification.portfolio import portfolio_readiness
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.qualification.first_party_verification import verify_first_party_page
from bd_master.research.hft_external_corroboration import assess_hft_external_article
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
from bd_master.research.crypto_payment_external_corroboration import assess_external_payment_claims
from bd_master.research.corroboration import assess_discovery_signal
from bd_master.research.identity_matching import match_signal_to_companies
from bd_master.research.identity_activity import assess_identity_activity_candidate
from bd_master.research.hft_market_snapshot import collect_attributed_hft_snapshot
from bd_master.research.priority_chain_dex import PriorityChainDexResearch
from bd_master.research.market_snapshot_collector import SnapshotRequest, collect_market_snapshots
from bd_master.sources.dex_screener_market_provider import (
    DexScreenerMarketDataProvider, canonical_network_id,
)
from bd_master.research.hft_market_trend import assess_hft_market_context_trend
from bd_master.orchestration import run_cycle
from bd_master.new_company_discovery import (scan_database as scan_new_company_domains, scan_web_search as discover_new_company_domains_from_web)
from bd_master.new_company_research import research_candidate as research_new_company_domain
from bd_master.sources.token_discovery import PublicTokenDiscovery, DEFAULT_CMC_QUERIES
from bd_master.token_discovery_cli import write_json_output
from bd_master.token_candidate_store import persist_token_candidates, list_token_candidates, set_token_candidate_review_status, list_token_candidate_review_events, link_token_candidate_to_company, list_token_candidate_company_links
from bd_master.token_enrichment_queue import (
    enqueue_token_candidates, pending_token_candidate_count,
    claim_token_candidate_batch, complete_token_candidate_batch,
    token_enrichment_queue_status,
)
from bd_master.token_candidate_research import research_token_candidate, list_token_candidate_project_observations
from bd_master.token_project_prospecting import research_token_project_prospects
from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.buying_intent import classify_discovery_signal
from bd_master.research.chain_registry import resolve_network_id



def _token_discovery_json_default(value):
    """Serialize exact decimal market values without converting through binary floats."""
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _authenticated_reviewer(requested: str | None = None) -> str:
    """Resolve the active GitHub CLI account; never trust a caller-supplied label."""
    try:
        result = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"],
            check=False, capture_output=True, text=True, timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            "Analyst review requires GitHub CLI (gh) installed and authenticated; "
            "run 'gh auth login' and retry"
        ) from exc
    login = result.stdout.strip()
    if result.returncode != 0 or not login:
        raise ValueError(
            "Unable to verify analyst identity with GitHub; run 'gh auth status' and 'gh auth login'"
        )
    import re
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", login):
        raise ValueError("GitHub returned an invalid reviewer login")
    if requested and requested.strip().casefold() != login.casefold():
        raise ValueError(f"Reviewer label does not match authenticated GitHub account ({login})")
    return login

def _require_protected_reviewer_api(operation: str) -> None:
    """Fail closed: legacy CLI actor labels are not authenticated reviewer sessions."""
    raise ValueError(
        f"{operation} is disabled in the legacy CLI. Use the authenticated reviewer API "
        "after Entra tenant configuration and reviewer provisioning; no actor label "
        "or local GitHub CLI identity is accepted as reviewer authorization."
    )


def _repository(args) -> SQLiteRepository:
    return SQLiteRepository(args.db)


def _load_token_market_history(args, candidates):
    """Collect one free exact-address DEX snapshot per candidate, then load its history."""
    repository = None
    collection = {
        "status": "NOT_REQUESTED",
        "requested_count": 0,
        "collected_count": 0,
        "saved_count": 0,
        "failed_requests": [],
        "link_candidates_enriched": 0,
    }
    try:
        if getattr(args, "persist", False):
            repository = _repository(args)
            requests = []
            seen = set()
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                network_id = resolve_network_id(candidate.get("network_id") or candidate.get("chain_id"))
                asset_identifier = candidate.get("token_address") or candidate.get("asset_identifier")
                if not isinstance(network_id, str) or not isinstance(asset_identifier, str):
                    continue
                network_id = canonical_network_id(network_id)
                key = (network_id, asset_identifier)
                if key in seen:
                    continue
                seen.add(key)
                requests.append(SnapshotRequest("dexscreener", network_id, asset_identifier))
            collection["requested_count"] = len(requests)
            if requests:
                market_provider = DexScreenerMarketDataProvider()
                result = collect_market_snapshots(
                    repository, [market_provider], requests,
                    max_requests=len(requests),
                )
                link_metadata = getattr(market_provider, "link_metadata_by_asset", {})
                for candidate in candidates:
                    if not isinstance(candidate, dict):
                        continue
                    network_id = resolve_network_id(
                        candidate.get("network_id") or candidate.get("chain_id")
                    )
                    asset_identifier = candidate.get("token_address") or candidate.get("asset_identifier")
                    if not isinstance(network_id, str) or not isinstance(asset_identifier, str):
                        continue
                    metadata = link_metadata.get((canonical_network_id(network_id), asset_identifier))
                    if not isinstance(metadata, dict) or not metadata.get("links"):
                        continue
                    existing_links = candidate.get("links")
                    if not isinstance(existing_links, list):
                        existing_links = []
                    seen_links = {
                        (str(item.get("type") or "").casefold(),
                         str(item.get("url") or item.get("handle") or "").casefold())
                        for item in existing_links if isinstance(item, dict)
                    }
                    for link in metadata["links"]:
                        key = (
                            str(link.get("type") or "").casefold(),
                            str(link.get("url") or link.get("handle") or "").casefold(),
                        )
                        if key[1] and key not in seen_links:
                            existing_links.append(dict(link))
                            seen_links.add(key)
                    candidate["links"] = existing_links[:60]
                    source_urls = candidate.get("source_urls")
                    if not isinstance(source_urls, list):
                        source_urls = []
                    if metadata.get("source_url") and metadata["source_url"] not in source_urls:
                        source_urls.append(metadata["source_url"])
                    candidate["source_urls"] = source_urls[:60]
                    collection["link_candidates_enriched"] += 1
                failed_requests = list(result.failed_requests)
                collection.update({
                    "status": (
                        "COMPLETED" if not failed_requests else
                        "PARTIAL" if result.collected_count or result.saved_observation_ids
                        else "UNAVAILABLE"
                    ),
                    "collected_count": result.collected_count,
                    "saved_count": len(result.saved_observation_ids),
                    "failed_requests": failed_requests,
                })
            else:
                collection["status"] = "NO_EXACT_ASSET_CANDIDATES"
        elif Path(args.db).is_file():
            repository = _repository(args)

        if repository is None:
            return {}, "DATABASE_NOT_AVAILABLE", collection

        history = {}
        seen_history = set()
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            network_id = candidate.get("chain_id") or candidate.get("network_id")
            asset_identifier = candidate.get("token_address") or candidate.get("asset_identifier")
            if not isinstance(network_id, str) or not isinstance(asset_identifier, str):
                continue
            network_id = canonical_network_id(network_id)
            history_key = f"{network_id}|{asset_identifier}"
            if history_key in seen_history:
                continue
            seen_history.add(history_key)
            history[history_key] = repository.list_market_observations(
                network_id=network_id, asset_identifier=asset_identifier, limit=5000,
            )
        return history, "AVAILABLE" if any(history.values()) else "NO_HISTORY", collection
    except Exception as exc:
        collection["status"] = "FAILED"
        collection["error_type"] = type(exc).__name__
        return {}, f"UNAVAILABLE:{type(exc).__name__}", collection


def _signed_automated_decision(decision: dict) -> dict:
    """Attribute persisted decisions to the authenticated software analyst."""
    return sign_automated_decision(decision)


def _run_multichain(args) -> None:
    """Run explicit, read-only multi-chain discovery or exact-token snapshots."""
    if args.multichain_command == "discover":
        research = PriorityChainDexResearch()
        result = research.discover_candidates(
            args.network_ids, include_boosts=not args.profiles_only,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False, default=_token_discovery_json_default))
        return
    if args.multichain_command == "research":
        research = PriorityChainDexResearch()
        research_options = {
            "include_boosts": not args.profiles_only,
            "max_candidates": args.max_candidates,
        }
        if getattr(args, "include_geckoterminal", False):
            research_options.update({
                "include_geckoterminal": True,
                "gecko_max_networks": getattr(args, "gecko_max_networks", 3),
            })
        result = research.research_discovered_candidates(
            args.network_ids, **research_options,
        )
        dossier_export = None
        export_path = getattr(args, "export_dossiers_jsonl", None)
        if export_path:
            dossier_export = str(export_prospect_dossiers(result, export_path))
        if dossier_export:
            result["dossier_export"] = dossier_export
        print(json.dumps(result, indent=2, ensure_ascii=False, default=_token_discovery_json_default))
        return
    if args.multichain_command == "pool-discover":
        research = PriorityChainDexResearch()
        result = research.discover_geckoterminal_pools(
            args.network_ids,
            include_trending=args.include_trending,
            max_networks=args.max_networks,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False, default=_token_discovery_json_default))
        return
    if args.multichain_command == "snapshot":
        provider = DexScreenerMarketDataProvider()
        failed_requests = []
        saved_ids = ()
        if args.dry_run:
            observations = provider.fetch_observations(args.network_id, args.asset_id)
        else:
            result = collect_market_snapshots(
                _repository(args),
                [provider],
                [SnapshotRequest("dexscreener", args.network_id, args.asset_id)],
                max_requests=1,
            )
            failed_requests = list(result.failed_requests)
            saved_ids = result.saved_observation_ids
            observations = (
                provider.fetch_observations(args.network_id, args.asset_id)
                if not failed_requests else []
            )
        output = {
            "network_id": args.network_id,
            "asset_identifier": args.asset_id,
            "collected_count": len(observations),
            "saved_observation_ids": list(saved_ids),
            "failed_requests": failed_requests,
            "dry_run": args.dry_run,
            "qualification_effect": "NONE",
            "review_status": "UNREVIEWED",
            "observations": [
                {
                    "venue_id": row.venue_id,
                    "metric_name": row.metric_name,
                    "value": row.value,
                    "unit": row.unit,
                    "period_start": row.period_start,
                    "period_end": row.period_end,
                    "provider_id": row.provider_id,
                    "source_url": row.source_url,
                    "retrieved_at": row.retrieved_at,
                    "verification_status": row.verification_status,
                    "methodology": row.methodology,
                }
                for row in observations
            ],
        }
        print(json.dumps(output, indent=2, ensure_ascii=False))
        if failed_requests:
            raise SystemExit(2)


def _run_discovery(args) -> None:
    pipeline = Pipeline(args.pipeline) if args.pipeline else None
    adapter = RSSDiscoveryAdapter(load_feeds(args.config))
    report = adapter.discover_with_report(pipeline)
    signals = report["signals"]
    inserted = 0
    if not args.dry_run and signals:
        inserted = _repository(args).save_signals(signals)
    print(json.dumps({
        "run_status": report["status"],
        "selected_feed_count": report["selected_feed_count"],
        "completed_feed_count": report["completed_feed_count"],
        "unavailable_feed_count": report["unavailable_feed_count"],
        "discovered": len(signals),
        "newly_persisted": inserted,
        "database": None if args.dry_run else args.db,
        "dry_run": args.dry_run,
        "feeds": report["feeds"],
        "signals": [
            {
                "signal_id": signal.signal_id,
                "pipeline": signal.pipeline.value,
                "source_name": signal.source_name,
                "publisher": signal.publisher,
                "title": signal.title,
                "summary": signal.summary,
                "article_url": signal.article_url,
                "feed_url": signal.feed_url,
                "published_at": signal.published_at,
                "matched_terms": list(signal.matched_terms),
                "observed_at": signal.observed_at.isoformat(),
                "review_state": "NEW",
                "qualification": "NOT_QUALIFIED_REQUIRES_COMPANY_RESEARCH",
                "buying_intent": classify_discovery_signal({
                    "article_url": signal.article_url,
                    "source_name": signal.source_name,
                    "publisher": signal.publisher,
                    "title": signal.title,
                    "summary": signal.summary,
                    "published_at": signal.published_at,
                    "observed_at": signal.observed_at,
                }),
            } for signal in signals
        ],
    }, indent=2, ensure_ascii=False))
    if args.fail_on_error and report["unavailable_feed_count"]:
        raise SystemExit(2)



def _run_web_search_discovery(args) -> None:
    """Search public web results for target prospects; persist as unqualified signals."""
    pipeline = Pipeline(args.pipeline) if args.pipeline else None
    report = discover_web_signals(
        pipeline=pipeline,
        max_results_per_query=args.limit,
        max_queries=args.max_queries,
    )
    signals = report.signals
    inserted = 0
    if not args.dry_run and signals:
        inserted = _repository(args).save_signals(
            signals, actor="duckduckgo_web_search",
        )
    print(json.dumps({
        "run_status": "COMPLETED" if any(
            item.get("status") == "OK" for item in report.source_status.values()
        ) else "UNAVAILABLE",
        "query_count": report.query_count,
        "result_count": len(signals),
        "newly_persisted": inserted,
        "dry_run": args.dry_run,
        "source_status": report.source_status,
        "signals": [
            {
                "signal_id": signal.signal_id,
                "pipeline": signal.pipeline.value,
                "source_name": signal.source_name,
                "publisher": signal.publisher,
                "title": signal.title,
                "summary": signal.summary,
                "article_url": signal.article_url,
                "matched_terms": list(signal.matched_terms),
                "observed_at": signal.observed_at.isoformat(),
                "review_state": "NEW",
                "qualification": "NOT_QUALIFIED_REQUIRES_COMPANY_RESEARCH",
                "buying_intent": classify_discovery_signal({
                    "article_url": signal.article_url,
                    "source_name": signal.source_name,
                    "publisher": signal.publisher,
                    "title": signal.title,
                    "summary": signal.summary,
                    "published_at": signal.published_at,
                    "observed_at": signal.observed_at,
                }),
            } for signal in signals
        ],
        "safety": {
            "search_provider": "DuckDuckGo HTML with DuckDuckGo Lite fallback",
            "paid_search_fallback": False,
            "qualification_usable": False,
            "companies_created": 0,
            "outreach_sent": False,
        },
    }, indent=2, ensure_ascii=False))
    if args.fail_on_source_error and any(
        item.get("status") != "OK" for item in report.source_status.values()
    ):
        raise SystemExit(2)


def _run_review(args) -> None:
    if args.review_command == "list":
        repo = _repository(args)
        print(json.dumps(repo.list_signals(args.state, args.pipeline), indent=2, ensure_ascii=False))
    elif args.review_command == "set-state":
        # Reject the legacy actor-label path before opening/initializing a database.
        _require_protected_reviewer_api("Signal state changes")
        repo = _repository(args)
        repo.update_signal_review(args.signal_id, args.target_state, _authenticated_reviewer(args.actor), args.notes)
        print(json.dumps({"updated": args.signal_id, "review_state": args.target_state}))
    elif args.review_command == "export":
        repo = _repository(args)
        path = export_signals(repo.list_signals(args.state, args.pipeline), args.destination)
        print(json.dumps({"exported_to": str(path)}))
    elif args.review_command == "promote":
        # Reject the legacy actor-label path before opening/initializing a database.
        _require_protected_reviewer_api("Signal promotion")
        repo = _repository(args)
        company_id = repo.promote_signal(
            signal_id=args.signal_id,
            company_name=args.company_name,
            website=args.website,
            first_party_evidence_url=args.evidence_url,
            first_party_evidence_excerpt=args.evidence_excerpt,
            actor=_authenticated_reviewer(args.actor),
            country=args.country,
        )
        print(json.dumps({"promoted": args.signal_id, "company_id": company_id,
                          "status": "REVIEW_REQUIRED"}))


def _run_evidence(args) -> None:
    _require_protected_reviewer_api("Evidence creation and independent-evidence review")


def _run_qualification(args) -> None:
    _require_protected_reviewer_api("Manual opportunity qualification")


def _run_contacts(args) -> None:
    if args.contact_command == "list":
        repo = _repository(args)
        print(json.dumps(repo.list_contacts(args.company_id), indent=2, ensure_ascii=False))
        return
    _require_protected_reviewer_api("Contact creation and candidate review")


def _run_research(args) -> None:
    if args.research_command == "hft-review-corroboration":
        # Block the legacy actor-label review before opening/initializing SQLite.
        _require_protected_reviewer_api("HFT external-corroboration review")
    repo = _repository(args)
    company = repo.get_company(args.company_id)
    if not company.get("website"):
        raise ValueError("Company has no official website recorded")
    if args.research_command == "fetch":
        result = inspect_first_party_page(company["website"], args.url, args.purpose)
    elif args.research_command == "hft-fetch":
        page = inspect_first_party_page(company["website"], args.url, args.purpose)
        observation = {
            "purpose": page["purpose"], "source_url": page["source_url"],
            "page_title": page["page_title"], "extracted_text": page["text"],
            "retrieved_at": page["retrieved_at"], "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        }
        assessment = assess_hft_first_party_observation(
            observation, official_website=company["website"],
            max_findings=args.max_findings,
        )
        assessment_id = repo.save_hft_activity_assessment(
            args.company_id, assessment, actor="research_automation",
        )
        result = {"page_observation": page, "assessment_id": assessment_id,
                  "assessment": assessment, "persisted": True}
    elif args.research_command == "hft-verify":
        page = inspect_first_party_page(company["website"], args.url, args.purpose)
        verification = verify_first_party_page(
            {"company_id": args.company_id, "name": company["name"], "website": company["website"]},
            {
                "source_url": page["source_url"], "page_title": page["page_title"],
                "text": page["text"], "retrieved_at": page["retrieved_at"],
            },
            Pipeline.MARKET_MAKING_HFT.value,
        )
        assessment_id = repo.save_first_party_verification(
            args.company_id, verification, actor="research_automation",
        )
        result = {
            "assessment_id": assessment_id,
            "verification": verification,
            "review_command": (
                "bd-master review-first-party-verification "
                f"{args.company_id} {assessment_id} --decision APPROVE_AS_EVIDENCE "
                "--confirm-source-identity --confirm-claim-attribution"
            ) if verification["status"] == "SOURCE_AND_IDENTITY_VERIFIED" else None,
            "qualification_usable": False,
        }
    elif args.research_command == "hft-assessments":
        result = {"assessments": repo.list_hft_activity_assessments(args.company_id)}
    elif args.research_command == "hft-market-snapshot":
        observation = collect_attributed_hft_snapshot(
            repo, args.company_id, args.symbol,
        )
        observation_id = None
        if args.persist:
            observation_id = repo.save_hft_market_observation(
                args.company_id, observation, actor="research_automation",
            )
        result = {
            "observation_id": observation_id,
            "observation": observation,
            "persisted": bool(args.persist),
        }
    elif args.research_command == "hft-market-observations":
        result = {"observations": repo.list_hft_market_observations(args.company_id)}
    elif args.research_command == "hft-market-trend":
        observations = repo.list_hft_market_observations(args.company_id)
        result = {"trend": assess_hft_market_context_trend(observations)}
    elif args.research_command == "payments-fetch":
        page = inspect_first_party_page(company["website"], args.url, args.purpose)
        observation = {
            "purpose": page["purpose"], "source_url": page["source_url"],
            "page_title": page["page_title"], "extracted_text": page["text"],
            "retrieved_at": page["retrieved_at"], "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        }
        assessment = assess_crypto_payment_first_party_observation(
            observation, official_website=company["website"],
            max_findings=args.max_findings,
        )
        assessment_id = repo.save_crypto_payment_assessment(
            args.company_id, assessment, actor="research_automation",
        )
        result = {"page_observation": page, "assessment_id": assessment_id,
                  "assessment": assessment, "persisted": True}
    elif args.research_command == "payment-assessments":
        result = {"assessments": repo.list_crypto_payment_assessments(args.company_id)}
    elif args.research_command == "payment-metric-claims-fetch":
        page = inspect_first_party_page(company["website"], args.url, args.purpose)
        observation = {
            "purpose": page["purpose"], "source_url": page["source_url"],
            "page_title": page["page_title"], "extracted_text": page["text"],
            "retrieved_at": page["retrieved_at"], "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        }
        claims = extract_crypto_payment_metric_claims(
            observation, official_website=company["website"],
            max_claims=args.max_claims,
        )
        claim_ids = repo.save_crypto_payment_metric_claims(
            args.company_id, claims, actor="research_automation",
        )
        result = {
            "page_observation": page,
            "claim_ids": claim_ids,
            "claims": claims,
            "persisted": True,
            "qualification_usable": False,
        }
    elif args.research_command == "payment-metric-claims":
        result = {
            "claims": repo.list_crypto_payment_metric_claims(args.company_id),
            "qualification_usable": False,
        }
    elif args.research_command == "hft-corroborate":
        if isinstance(args.max_articles, bool) or not 1 <= args.max_articles <= 20:
            raise ValueError("max_articles must be between 1 and 20")
        prior = repo.list_hft_external_corroboration(args.company_id)
        signals = repo.list_company_discovery_signals(args.company_id)
        candidates = []
        errors = []
        seen_urls = set()
        prior_sources = [item.get("publisher_domain", "") for item in prior if item.get("publisher_domain")]
        prior_fingerprints = [
            item.get("candidate", {}).get("content_fingerprint")
            for item in prior if item.get("candidate", {}).get("content_fingerprint")
        ]
        for signal in signals:
            article_url = signal.get("article_url") or signal.get("source_url")
            if not isinstance(article_url, str) or article_url in seen_urls:
                continue
            seen_urls.add(article_url)
            if len(candidates) + len(errors) >= args.max_articles:
                break
            try:
                page = inspect_first_party_page(article_url, article_url, purpose="company")
                observation = {
                    "source_url": page["source_url"],
                    "page_title": page["page_title"],
                    "extracted_text": page["text"],
                    "retrieved_at": page["retrieved_at"],
                    "published_at": page.get("published_at"),
                }
                candidate = assess_hft_external_article(
                    company, company["website"], observation,
                    prior_source_urls=prior_sources,
                    prior_content_fingerprints=prior_fingerprints,
                )
                candidate_id = None
                if args.persist:
                    candidate_id = repo.save_hft_external_corroboration(
                        args.company_id, candidate, actor="research_automation",
                    )
                candidates.append({"corroboration_id": candidate_id, "candidate": candidate})
                prior_sources.append(candidate["publisher_domain"])
                prior_fingerprints.append(candidate["content_fingerprint"])
            except Exception as exc:
                errors.append({
                    "article_url": article_url,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        result = {
            "candidates": candidates,
            "errors": errors,
            "articles_attempted": len(seen_urls),
            "persisted": bool(args.persist),
            "qualification_usable": False,
        }
    elif args.research_command == "hft-corroboration":
        result = {
            "candidates": repo.list_hft_external_corroboration(args.company_id),
            "qualification_usable": False,
        }
    elif args.research_command == "hft-review-corroboration":
        result = repo.review_hft_external_corroboration(
            args.company_id, args.corroboration_id, args.decision, _authenticated_reviewer(args.reviewer),
            claim_category=args.claim_category, metric_name=args.metric_name,
            metric_value=args.metric_value, method=args.method,
            evidence_confidence=args.evidence_confidence,
            company_attribution_confirmed=args.confirm_company_attribution,
            activity_claim_attribution_confirmed=args.confirm_activity_claim_attribution,
            independent_publisher_confirmed=args.confirm_independent_publisher,
            notes=args.notes,
        )
    elif args.research_command == "payment-corroborate":
        if isinstance(args.max_articles, bool) or not 1 <= args.max_articles <= 20:
            raise ValueError("max_articles must be between 1 and 20")
        first_party_claims = repo.list_crypto_payment_metric_claims(args.company_id)
        prior_external_candidates = repo.list_crypto_payment_external_corroboration(args.company_id)
        signals = repo.list_company_discovery_signals(args.company_id)
        candidates = []
        errors = []
        seen_urls = set()
        for signal in signals:
            article_url = signal.get("article_url") or signal.get("source_url")
            if not isinstance(article_url, str) or article_url in seen_urls:
                continue
            seen_urls.add(article_url)
            if len(candidates) + len(errors) >= args.max_articles:
                break
            try:
                page = inspect_first_party_page(
                    article_url, article_url, purpose="company",
                )
                observation = {
                    "source_url": page["source_url"],
                    "page_title": page["page_title"],
                    "extracted_text": page["text"],
                    "retrieved_at": page["retrieved_at"],
                }
                candidate = assess_external_payment_claims(
                    company, company["website"], observation, first_party_claims,
                    prior_external_candidates,
                )
                candidate_id = None
                if args.persist:
                    candidate_id = repo.save_crypto_payment_external_corroboration(
                        args.company_id, candidate, actor="research_automation",
                    )
                candidates.append({
                    "corroboration_id": candidate_id,
                    "candidate": candidate,
                })
                prior_external_candidates.append({
                    "corroboration_id": candidate_id,
                    "candidate": candidate,
                })
            except Exception as exc:
                errors.append({
                    "article_url": article_url,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        result = {
            "candidates": candidates,
            "errors": errors,
            "articles_attempted": len(seen_urls),
            "persisted": bool(args.persist),
            "qualification_usable": False,
        }
    elif args.research_command == "payment-corroboration":
        result = {
            "candidates": repo.list_crypto_payment_external_corroboration(args.company_id),
            "qualification_usable": False,
        }
    elif args.research_command == "corroborate-signals":
        candidates = []
        for signal in repo.list_company_discovery_signals(args.company_id):
            assessment = assess_discovery_signal(signal, official_website=company["website"])
            candidate_id = repo.save_corroboration_candidate(
                args.company_id, assessment, actor="research_automation",
            )
            candidates.append({"candidate_id": candidate_id, "assessment": assessment})
        result = {"corroboration_candidates": candidates, "count": len(candidates)}
    elif args.research_command == "corroboration":
        result = {"corroboration_candidates": repo.list_corroboration_candidates(args.company_id)}
    elif args.research_command == "people-fetch":
        result = discover_public_people(
            official_website=company["website"], page_url=args.url,
            company_name=company["name"],
        )
        inserted = 0
        if args.persist:
            inserted = repo.save_public_contact_candidates(
                args.company_id, result, actor="research_automation",
            )
        result["candidate_records_persisted"] = inserted
        result["persisted"] = bool(args.persist)
    elif args.research_command == "people-candidates":
        result = {
            "candidates": repo.list_public_contact_candidates(args.company_id),
            "qualification_effect": "NONE",
        }
    elif args.research_command == "discover-links":
        result = discover_first_party_research_links(company["website"], args.max_candidates)
    elif args.research_command == "pages":
        result = {"observations": repo.list_research_page_observations(args.company_id, args.purpose)}
    else:
        raise ValueError("Unsupported research command")
    result["company_id"] = args.company_id
    result["company_name"] = company["name"]
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _run_automated_decision(args) -> None:
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Decision input JSON must be an object")
    company_id = payload.get("company_id")
    pipeline = payload.get("pipeline")
    metrics = payload.get("commercial_metrics", {})
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("Decision input JSON must include company_id")
    if not isinstance(pipeline, str) or not pipeline.strip():
        raise ValueError("Decision input JSON must include pipeline")
    if not isinstance(metrics, dict):
        raise ValueError("commercial_metrics must be an object")
    repo = _repository(args)
    company = repo.get_company(company_id)
    # Never trust hard-check, identity, or evidence assertions supplied in a
    # JSON file. Rebuild those fields exclusively from reviewed DB evidence.
    reviewed_payload = build_reviewed_evidence_payload(
        repo, company_id, pipeline, metrics,
    )
    decision = _signed_automated_decision(evaluate_candidate(reviewed_payload).to_dict())
    decision_id = repo.save_automated_decision(company_id, decision, ANALYST_PRINCIPAL)
    print(json.dumps({
        "decision_id": decision_id,
        "company_id": company_id,
        "company_name": company["name"],
        "pipeline": decision["pipeline"],
        "status": decision["status"],
        "submission_eligible": decision["submission_eligible"],
        "opportunity_score": decision["opportunity_score"],
        "evidence_confidence": decision["evidence_confidence"],
        "identity_status": reviewed_payload["identity_status"],
        "hard_checks": reviewed_payload["hard_checks"],
        "evidence_records_used": len(reviewed_payload["evidence"]),
        "stale_evidence_excluded": reviewed_payload["stale_evidence"],
        "stale_metrics_excluded": reviewed_payload["stale_metrics"],
        "reasons": decision["reasons"],
    }, indent=2, ensure_ascii=False))


def _run_qualification_readiness(args) -> None:
    metrics = {}
    if args.metrics:
        metrics = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
        if not isinstance(metrics, dict):
            raise ValueError("Metrics JSON must contain a commercial_metrics object")
    result = qualification_readiness(
        _repository(args), args.company_id, args.pipeline, metrics,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _run_metric_command(args) -> None:
    if args.metric_command == "list":
        repo = _repository(args)
        result = {
            "company_id": args.company_id,
            "pipeline": args.pipeline,
            "metrics": repo.list_reviewed_commercial_metrics(args.company_id, args.pipeline),
        }
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    _require_protected_reviewer_api("Commercial metric creation and payment-claim review")


def _run_evaluate_ready(args) -> None:
    repo = _repository(args)
    pipelines = [args.pipeline] if args.pipeline else [
        Pipeline.MARKET_MAKING_HFT.value, Pipeline.CRYPTO_PAYMENTS.value,
    ]
    evaluated = []
    skipped = 0
    errors = []
    for company in repo.list_companies():
        for pipeline in pipelines:
            metrics = repo.list_reviewed_commercial_metrics(company["company_id"], pipeline)
            evidence = repo.list_pipeline_evidence(company["company_id"], pipeline)
            if not evidence and not metrics:
                skipped += 1
                continue
            try:
                payload = build_reviewed_evidence_payload(
                    repo, company["company_id"], pipeline, metrics,
                )
                decision = _signed_automated_decision(evaluate_candidate(payload).to_dict())
                decision_id = repo.save_automated_decision(
                    company["company_id"], decision, actor=ANALYST_PRINCIPAL,
                )
                evaluated.append({
                    "company_id": company["company_id"],
                    "company_name": company["name"],
                    "pipeline": pipeline,
                    "decision_id": decision_id,
                    "status": decision["status"],
                    "submission_eligible": decision["submission_eligible"],
                    "opportunity_score": decision["opportunity_score"],
                    "evidence_confidence": decision["evidence_confidence"],
                    "missing_hard_checks": [
                        name for name, status in payload["hard_checks"].items()
                        if status != "PASS"
                    ],
                    "fresh_metric_names": sorted(payload["commercial_metrics"]),
                    "stale_evidence_excluded": payload["stale_evidence"],
                    "stale_metrics_excluded": payload["stale_metrics"],
                })
            except Exception as exc:
                errors.append({
                    "company_id": company["company_id"],
                    "pipeline": pipeline,
                    "error": f"{type(exc).__name__}: {exc}",
                })
    submissions = repo.list_submissions(args.pipeline)
    print(json.dumps({
        "run_type": "REVIEWED_EVIDENCE_AUTOMATED_EVALUATION",
        "evaluated_count": len(evaluated),
        "skipped_without_reviewed_inputs": skipped,
        "error_count": len(errors),
        "results": evaluated,
        "errors": errors,
        "current_submission_count": len(submissions),
        "outreach_sent": False,
        "trading_or_payments_performed": False,
    }, indent=2, ensure_ascii=False))
    if errors and args.fail_on_error:
        raise SystemExit(2)


def _run_portfolio_readiness(args) -> None:
    result = portfolio_readiness(_repository(args), args.pipeline)
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _run_reviewed_decision(args) -> None:
    metrics = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
    if not isinstance(metrics, dict):
        raise ValueError("Metrics JSON must contain a commercial_metrics object")
    repo = _repository(args)
    payload = build_reviewed_evidence_payload(
        repo, args.company_id, args.pipeline, metrics,
    )
    decision = _signed_automated_decision(evaluate_candidate(payload).to_dict())
    decision_id = repo.save_automated_decision(args.company_id, decision, ANALYST_PRINCIPAL)
    company = repo.get_company(args.company_id)
    print(json.dumps({
        "decision_id": decision_id,
        "company_id": args.company_id,
        "company_name": company["name"],
        "pipeline": decision["pipeline"],
        "status": decision["status"],
        "submission_eligible": decision["submission_eligible"],
        "opportunity_score": decision["opportunity_score"],
        "evidence_confidence": decision["evidence_confidence"],
        "hard_checks": payload["hard_checks"],
        "identity_status": payload["identity_status"],
        "evidence_records_used": len(payload["evidence"]),
        "stale_evidence_excluded": payload["stale_evidence"],
        "stale_metrics_excluded": payload["stale_metrics"],
        "reasons": decision["reasons"],
    }, indent=2, ensure_ascii=False))


def _run_identity_matching(args) -> None:
    repo = _repository(args)
    signals = repo.list_unlinked_discovery_signals()
    companies = repo.list_identity_match_companies()
    saved = []
    for signal in signals:
        for match in match_signal_to_companies(signal, companies):
            candidate_id = repo.save_identity_match_candidate(match, actor="research_automation")
            saved.append({"candidate_id": candidate_id, "match": match})
    print(json.dumps({
        "signals_scanned": len(signals),
        "registered_companies_checked": len(companies),
        "identity_match_candidates": saved,
        "candidate_count": len(saved),
        "signals_linked_or_promoted": 0,
        "qualification_effect": "NONE",
    }, indent=2, ensure_ascii=False))


def _run_identity_activity(args) -> None:
    repo = _repository(args)
    candidates = []
    for record in repo.list_identity_match_candidates():
        if record["status"] != "IDENTITY_MATCH_CANDIDATE":
            continue
        assessment = assess_identity_activity_candidate(record)
        convergence_id = repo.save_identity_activity_candidate(
            record["candidate_id"], assessment, actor="research_automation",
        )
        candidates.append({"convergence_id": convergence_id, "assessment": assessment})
    print(json.dumps({
        "identity_candidates_scanned": len(repo.list_identity_match_candidates()),
        "convergence_candidates": candidates,
        "candidate_count": len(candidates),
        "qualification_effect": "NONE",
    }, indent=2, ensure_ascii=False))


def _run_first_party_verification_review(args) -> None:
    _require_protected_reviewer_api("First-party verification review")
    result = _repository(args).review_first_party_verification(
        args.company_id, args.assessment_id, args.decision, _authenticated_reviewer(args.reviewer),
        source_identity_confirmed=args.confirm_source_identity,
        claim_attribution_confirmed=args.confirm_claim_attribution,
        notes=args.notes,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _run_submissions(args) -> None:
    submissions = _repository(args).list_submissions(args.pipeline)
    exports = {}
    if args.export_csv:
        destination = export_submissions(submissions, args.export_csv)
        exports["csv_path"] = str(destination)
    if getattr(args, "export_jsonl", None):
        destination = export_submissions_jsonl(submissions, args.export_jsonl)
        exports["jsonl_path"] = str(destination)
    if exports:
        result = {
            "exported": True,
            "submission_count": len(submissions),
            "decision_makers_exported": sum(item.get("decision_maker_count", 0) for item in submissions),
            "outreach_sent": False,
            "outreach_authorized": False,
            **exports,
        }
    else:
        result = submissions
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _research_public_contacts_for_service_prospects(repo, prospects, max_companies: int = 10) -> dict:
    """Research one official team page per bounded set of prospects; save candidates only."""
    if isinstance(max_companies, bool) or not isinstance(max_companies, int) or not 1 <= max_companies <= 50:
        raise ValueError("max_contact_companies must be an integer from 1 to 50")
    companies = {}
    for item in prospects:
        companies.setdefault(item["company_id"], item)
    researched = inserted = skipped = failed = 0
    outcomes = []
    for company_id, item in list(companies.items())[:max_companies]:
        if repo.list_contacts(company_id) or repo.list_public_contact_candidates(company_id):
            skipped += 1
            outcomes.append({"company_id": company_id, "status": "CONTACTS_OR_CANDIDATES_ALREADY_EXIST"})
            continue
        researched += 1
        try:
            links = discover_first_party_research_links(item["website"], max_candidates=10)
            candidates = links.get("candidate_urls", {}).get("decision_makers", [])
            if not candidates:
                outcomes.append({"company_id": company_id, "status": "NO_OFFICIAL_DECISION_MAKER_PAGE_FOUND"})
                continue
            selected = candidates[0]
            people = discover_public_people(
                official_website=item["website"],
                page_url=selected["url"],
                company_name=item["name"],
            )
            saved = repo.save_public_contact_candidates(company_id, people)
            inserted += saved
            outcomes.append({
                "company_id": company_id,
                "status": "UNREVIEWED_PUBLIC_CONTACT_CANDIDATES_SAVED" if saved
                else "NO_EXPLICIT_PERSON_JSON_LD_FOUND",
                "candidate_count": saved,
                "source_url": people.get("source_url"),
            })
        except Exception as exc:
            failed += 1
            outcomes.append({
                "company_id": company_id,
                "status": "RESEARCH_FAILED",
                "error": type(exc).__name__,
            })
    return {
        "companies_researched": researched,
        "companies_skipped": skipped,
        "candidates_saved": inserted,
        "failures": failed,
        "outcomes": outcomes,
        "safety": {
            "official_domain_only": True,
            "maximum_team_pages_per_company": 1,
            "unreviewed_candidates_only": True,
            "contacts_promoted": 0,
            "outreach_authorized": False,
        },
    }


def _filter_opportunity_type(prospects: list[dict], opportunity_type: str | None) -> list[dict]:
    """Select one independently evidenced opportunity type without merging company mandates."""
    if opportunity_type is None:
        return prospects
    return [
        item for item in prospects
        if isinstance(item, dict) and item.get("opportunity_type") == opportunity_type
    ]


def _run_service_prospects(args) -> None:
    repo = _repository(args)
    companies_scanned = len(repo.list_companies())
    qualified_submissions = repo.list_submissions(args.pipeline)
    discovery_diagnostics = {}
    prospects = _filter_opportunity_type(
        repo.list_service_prospect_candidates(args.pipeline, diagnostics=discovery_diagnostics),
        getattr(args, "opportunity_type", None),
    )
    contact_research = (
        _research_public_contacts_for_service_prospects(
            repo, prospects, args.max_contact_companies,
        ) if args.research_contacts else None
    )
    if contact_research is not None:
        prospects = _filter_opportunity_type(
            repo.list_service_prospect_candidates(args.pipeline, diagnostics=discovery_diagnostics),
            getattr(args, "opportunity_type", None),
        )
    persisted = repo.save_service_prospect_opportunities(prospects)
    opportunity_type_counts = {}
    contact_status_counts = {}
    for item in prospects:
        opportunity_type = item.get("opportunity_type", "UNSPECIFIED")
        opportunity_type_counts[opportunity_type] = opportunity_type_counts.get(opportunity_type, 0) + 1
        contact_status = item.get("contact_research_status", "UNSPECIFIED")
        contact_status_counts[contact_status] = contact_status_counts.get(contact_status, 0) + 1
    candidate_company_count = len({item.get("company_id") for item in prospects})
    result = {
        "run_status": "PARTIAL" if (
            discovery_diagnostics.get("processing_errors")
            or (contact_research is not None and contact_research.get("failures", 0))
        ) else "COMPLETED",
        "pipeline_filter": args.pipeline,
        "discovery_diagnostics": discovery_diagnostics,
        "companies_scanned": companies_scanned,
        "qualified_submission_count": len(qualified_submissions),
        "service_prospect_candidate_count": len(prospects),
        "service_prospect_company_count": candidate_company_count,
        "companies_without_service_match": max(0, companies_scanned - candidate_company_count),
        "opportunity_type_counts": dict(sorted(opportunity_type_counts.items())),
        "contact_research_status_counts": dict(sorted(contact_status_counts.items())),
        "persisted_opportunities": persisted,
        "contact_research": contact_research,
        "outreach_sent": False,
        "outreach_authorized": False,
        "qualification_note": (
            "Service prospect candidates require analyst review and are not qualified submissions. "
            "Companies without a service match are not necessarily rejected; this run found no matching candidate."
        ),
    }
    export_csv = getattr(args, "export_csv", None)
    export_jsonl = getattr(args, "export_jsonl", None)
    if export_csv or export_jsonl:
        result.update({
            "exported": True,
            "csv_opportunity_count": len(prospects) if export_csv else 0,
            "jsonl_opportunity_count": len(prospects) if export_jsonl else 0,
            "decision_makers_exported": sum(item.get("decision_maker_count", 0) for item in prospects),
        })
        if export_csv:
            destination = export_submissions(prospects, export_csv)
            result["csv_path"] = str(destination)
        if export_jsonl:
            destination = export_submissions_jsonl(prospects, export_jsonl)
            result["jsonl_path"] = str(destination)
    else:
        result["opportunities"] = prospects
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.fail_on_error and result["run_status"] != "COMPLETED":
        raise SystemExit(2)




def _market_candidate_identity(chain_id, token_address):
    """Normalize EVM address casing only; preserve case-sensitive non-EVM identifiers."""
    if not isinstance(chain_id, str) or not isinstance(token_address, str):
        return None
    chain = chain_id.strip().casefold()
    address = token_address.strip()
    if chain in {
        "ethereum", "eth", "eip155:1", "bsc", "eip155:56", "base", "eip155:8453",
        "arbitrum", "eip155:42161", "polygon", "eip155:137", "avalanche",
        "eip155:43114", "optimism", "eip155:10",
    }:
        address = address.lower()
    return chain, address


def _attach_dex_market_research_to_token_candidates(
    candidates: list[dict], market_report: dict,
) -> int:
    """Attach exact-address pool metrics and project links without mixing market scopes."""
    from bd_master.research.market_gap_signals import detect_market_gap_signals

    by_identity = {
        _market_candidate_identity(row.get("chain_id"), row.get("token_address")): row
        for row in market_report.get("candidates", [])
        if isinstance(row, dict)
    }
    attached = 0
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        row = by_identity.get(_market_candidate_identity(
            candidate.get("chain_id"), candidate.get("token_address"),
        ))
        if row is None:
            continue
        candidate["dex_market_research"] = {
            key: row.get(key) for key in (
                "status", "observed_at", "source_url", "pair_count",
                "primary_pair", "source_failure", "qualification_effect",
                "aggregation_policy",
            )
        }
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
        existing_links = candidate.get("links")
        if not isinstance(existing_links, list):
            existing_links = []
        seen_links = {
            (str(item.get("type") or "").casefold(),
             str(item.get("url") or item.get("handle") or "").casefold())
            for item in existing_links if isinstance(item, dict)
        }
        for link in row.get("project_links", []) if isinstance(row.get("project_links"), list) else []:
            if not isinstance(link, dict):
                continue
            key = (
                str(link.get("type") or "").casefold(),
                str(link.get("url") or link.get("handle") or "").casefold(),
            )
            if key[1] and key not in seen_links:
                existing_links.append(dict(link))
                seen_links.add(key)
        candidate["links"] = existing_links[:60]
        candidate["market_gap_assessment"] = detect_market_gap_signals(
            candidate, observed_at=row.get("observed_at"),
        )
        attached += 1
    return attached


def _run_token_discovery_for_lead_run(args) -> dict:
    """Run the bounded token/company discovery CLI as an isolated lead-run stage."""
    gecko_pages = getattr(args, "token_discovery_gecko_pages", 0)
    max_seeds = getattr(args, "token_discovery_max_attribution_seeds", 20)
    max_dex_candidates = getattr(args, "token_discovery_max_dex_market_candidates", 20)
    if isinstance(gecko_pages, bool) or not isinstance(gecko_pages, int) or not 0 <= gecko_pages <= 10:
        raise ValueError("token_discovery_gecko_pages must be between 0 and 10")
    if isinstance(max_seeds, bool) or not isinstance(max_seeds, int) or not 1 <= max_seeds <= 100:
        raise ValueError("token_discovery_max_attribution_seeds must be between 1 and 100")
    if isinstance(max_dex_candidates, bool) or not isinstance(max_dex_candidates, int) or not 1 <= max_dex_candidates <= 50:
        raise ValueError("token_discovery_max_dex_market_candidates must be between 1 and 50")

    requested_json = getattr(args, "export_token_research_json", None)
    requested_csv = getattr(args, "export_token_company_prospects_csv", None)
    with tempfile.TemporaryDirectory(prefix="bd-master-token-discovery-") as temporary:
        report_path = Path(requested_json) if requested_json else Path(temporary) / "token-research.json"
        command = [
            "token-discovery",
            "--db", args.db,
            "--gecko-pages", str(gecko_pages),
            "--max-attribution-seeds", str(max_seeds),
            "--max-dex-market-candidates", str(max_dex_candidates),
            "--persist",
            "--company-contacts",
            "--output", str(report_path),
        ]
        if requested_csv:
            command.extend(["--company-prospects-csv", str(requested_csv)])
        if not getattr(args, "skip_token_discovery_cex_orderbooks", False):
            command.append("--cex-orderbooks")
        slippage_notional = getattr(args, "token_discovery_cex_slippage_trade_notional_quote", None)
        if slippage_notional is not None:
            command.extend(["--cex-slippage-trade-notional-quote", str(slippage_notional)])
        if getattr(args, "token_discovery_enable_cmc_api", False):
            command.append("--enable-cmc-api")
        if getattr(args, "token_discovery_enable_dextools_api", False):
            command.append("--enable-dextools-api")

        # Reuse the canonical CLI implementation so lead-run and token-discovery
        # cannot drift in attribution, contact, payment-research or safety logic.
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                main(command)
            except SystemExit as exc:
                if exc.code not in (None, 0):
                    raise RuntimeError(f"token-discovery exited with status {exc.code}") from exc
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report.setdefault("safety", {})
        if report["safety"].get("outreach_sent") is not False:
            raise ValueError("token-discovery safety contract did not confirm outreach_sent=false")
        if report["safety"].get("paid_services_required") is not False:
            raise ValueError("token-discovery safety contract did not confirm paid_services_required=false")
        if report["safety"].get("qualification_usable") is not False:
            raise ValueError("token-discovery safety contract did not confirm qualification_usable=false")
        if requested_json:
            report["report_export"] = str(report_path)
            for detail_key in (
                "candidates", "company_prospects",
                "token_company_attribution_research", "company_contact_research",
            ):
                report.pop(detail_key, None)
        if requested_csv:
            report["company_prospects_csv"] = str(requested_csv)
        return report


def _run_company_domain_discovery_for_lead_run(args) -> dict:
    """Run free web-domain discovery and bounded first-party company service research."""
    max_domains = getattr(args, "company_domain_max_candidates", 50)
    max_queries = getattr(args, "company_domain_max_queries", 6)
    results_per_query = getattr(args, "company_domain_search_results_per_query", 10)
    if isinstance(max_domains, bool) or not isinstance(max_domains, int) or not 1 <= max_domains <= 50:
        raise ValueError("company_domain_max_candidates must be between 1 and 50")
    if isinstance(max_queries, bool) or not isinstance(max_queries, int) or not 1 <= max_queries <= 12:
        raise ValueError("company_domain_max_queries must be between 1 and 12")
    if isinstance(results_per_query, bool) or not isinstance(results_per_query, int) or not 1 <= results_per_query <= 20:
        raise ValueError("company_domain_search_results_per_query must be between 1 and 20")

    requested_json = getattr(args, "export_company_domain_prospects_json", None)
    requested_csv = getattr(args, "export_company_domain_prospects_csv", None)
    with tempfile.TemporaryDirectory(prefix="bd-master-company-domains-") as temporary:
        report_path = Path(requested_json) if requested_json else Path(temporary) / "company-domain-prospects.json"
        command = [
            "research-discovered-company-domains",
            "--db", str(args.db),
            "--limit", str(max_domains),
            "--max-queries", str(max_queries),
            "--search-results-per-query", str(results_per_query),
            "--web-search",
            "--persist",
            "--output", str(report_path),
        ]
        company_domain_pipeline = getattr(args, "company_domain_pipeline", None)
        if company_domain_pipeline:
            command.extend(["--pipeline", str(company_domain_pipeline)])
        if requested_csv:
            command.extend(["--csv", str(requested_csv)])
        with contextlib.redirect_stdout(io.StringIO()):
            main(command)
        if not report_path.is_file():
            raise RuntimeError("company-domain discovery completed without its JSON report")
        report = json.loads(report_path.read_text(encoding="utf-8"))

    identity = report.get("identity_research", {})
    company_records_created = int(identity.get("company_records_created", 0) or 0)
    if company_records_created != 0:
        raise RuntimeError("company-domain discovery must not register company records")
    safety_value = report.get("safety")
    safety = safety_value if isinstance(safety_value, dict) else {}
    if (
        report.get("outreach_sent") is True
        or safety.get("outreach_sent") is True
        or report.get("qualification_effect") not in (None, "NONE", "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE")
        or safety.get("qualification_effect") not in (None, "NONE", "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE")
    ):
        raise RuntimeError("company-domain research must not qualify prospects or send outreach")
    if not requested_json:
        report["status"] = "COMPLETED"
        report["qualification_effect"] = "NONE"
        report["outreach_sent"] = False
        if requested_csv:
            report["company_prospects_csv"] = str(requested_csv)
        return report
    contacts = report.get("contact_research", {})
    services = report.get("service_research", {})
    web_search = report.get("web_search", {})
    domain_research = report.get("domain_research", {})
    summary = {
        "status": "COMPLETED",
        "record_type": report.get("record_type"),
        "company_count": report.get("company_count", 0),
        "activity_based_service_fit_candidate_count": report.get(
            "activity_based_service_fit_candidate_count", 0,
        ),
        "service_provider_or_competitor_count": report.get(
            "service_provider_or_competitor_count", 0,
        ),
        "identity_research": {
            "identity_candidates_loaded": identity.get("identity_candidates_loaded", 0),
            "company_records_created": identity.get("company_records_created", 0),
        },
        "contact_research": {
            "channels_found": contacts.get("channels_found", 0),
            "failures": contacts.get("failures", []),
        },
        "service_research": {
            "source_status_counts": services.get("source_status_counts", {}),
            "pages_attempted": services.get("pages_attempted", 0),
            "pages_fetched": services.get("pages_fetched", 0),
        },
        "web_search": {
            "candidate_count": web_search.get("candidate_count", 0),
            "new_candidates_persisted": web_search.get("new_candidates_persisted", 0),
        },
        "domain_research": {
            "researched_count": domain_research.get("researched_count", 0),
            "identity_candidates_found": domain_research.get("identity_candidates_found", 0),
            "fetch_failed_count": domain_research.get("fetch_failed_count", 0),
        },
        "qualification_effect": "NONE",
        "outreach_sent": False,
    }
    if requested_json:
        summary["report_export"] = str(report_path)
    if requested_csv:
        summary["company_prospects_csv"] = str(requested_csv)
    return summary


def _run_lead_run(args) -> None:
    """Run bounded discovery, multichain token research, service-fit leads and exports."""
    repo = _repository(args)
    discovery = run_cycle(
        repo,
        config_path=args.config,
        pipeline=args.pipeline,
        persist=True,
        actor=args.actor,
        max_research_companies=args.max_research_companies,
        max_corroboration_articles=args.max_corroboration_articles,
        evaluate_reviewed=args.evaluate_reviewed,
        autonomous=False,
    )

    token_discovery = None
    if getattr(args, "include_token_discovery", True):
        try:
            token_discovery = _run_token_discovery_for_lead_run(args)
        except Exception as exc:
            token_discovery = {
                "status": "UNAVAILABLE",
                "error_type": type(exc).__name__,
                "safety": {
                    "paid_services_required": False,
                    "qualification_usable": False,
                    "outreach_sent": False,
                },
            }

    company_domain_discovery = None
    if getattr(args, "include_company_domain_discovery", True):
        try:
            company_domain_discovery = _run_company_domain_discovery_for_lead_run(args)
        except Exception as exc:
            company_domain_discovery = {
                "status": "UNAVAILABLE",
                "error_type": type(exc).__name__,
                "qualification_effect": "NONE",
                "outreach_sent": False,
            }

    multichain_research = None
    if getattr(args, "include_multichain", True):
        network_ids = getattr(args, "multichain_network_ids", None) or [
            "eip155:1", "solana", "eip155:56", "eip155:8453",
            "eip155:42161", "eip155:137", "tron", "eip155:43114",
            "ton", "sui", "aptos", "eip155:10", "hyperliquid",
        ]
        max_candidates = getattr(args, "multichain_max_candidates", 10)
        if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 50:
            raise ValueError("multichain_max_candidates must be between 1 and 50")
        research_options = {"max_candidates": max_candidates}
        if getattr(args, "multichain_include_geckoterminal", False):
            research_options.update({
                "include_geckoterminal": True,
                "gecko_max_networks": 3,
            })
        try:
            multichain_research = PriorityChainDexResearch().research_discovered_candidates(
                network_ids, **research_options,
            )
            dossier_path = getattr(args, "export_multichain_dossiers_jsonl", None)
            if dossier_path:
                multichain_research["dossier_export"] = str(
                    export_prospect_dossiers(multichain_research, dossier_path)
                )
                # Keep the main run report compact when the complete dossiers have
                # been written to the dedicated JSONL artifact.
                multichain_research = {
                    key: value for key, value in multichain_research.items()
                    if key != "candidates"
                }
        except Exception as exc:
            multichain_research = {
                "status": "UNAVAILABLE",
                "error_type": type(exc).__name__,
                "source_failures": [
                    f"multichain token research failed: {type(exc).__name__}"
                ],
                "qualification_effect": "NONE",
            }

    qualified = repo.list_submissions(args.pipeline)
    diagnostics = {}
    prospects = _filter_opportunity_type(
        repo.list_service_prospect_candidates(args.pipeline, diagnostics=diagnostics),
        getattr(args, "opportunity_type", None),
    )
    contact_research = None
    if args.research_contacts:
        contact_research = _research_public_contacts_for_service_prospects(
            repo, prospects, args.max_contact_companies,
        )
        prospects = _filter_opportunity_type(
            repo.list_service_prospect_candidates(args.pipeline, diagnostics=diagnostics),
            getattr(args, "opportunity_type", None),
        )
    persisted_opportunities = repo.save_service_prospect_opportunities(prospects)
    opportunity_type_counts: dict[str, int] = {}
    for prospect in prospects:
        opportunity_type = prospect.get("opportunity_type", "UNSPECIFIED")
        opportunity_type_counts[opportunity_type] = opportunity_type_counts.get(opportunity_type, 0) + 1

    exports = {}
    if args.export_prospects_jsonl:
        destination = export_submissions_jsonl(prospects, args.export_prospects_jsonl)
        exports["prospects_jsonl"] = str(destination)
    if args.export_qualified_jsonl:
        destination = export_submissions_jsonl(qualified, args.export_qualified_jsonl)
        exports["qualified_jsonl"] = str(destination)

    errors = list(discovery.get("errors", []))
    errors.extend(diagnostics.get("processing_errors", []))
    if token_discovery:
        if token_discovery.get("status") == "UNAVAILABLE":
            errors.append(
                f"token discovery failed: {token_discovery.get('error_type', 'UnknownError')}"
            )
        for source, status in token_discovery.get("source_status", {}).items():
            if isinstance(status, dict) and status.get("status") == "UNAVAILABLE":
                errors.append(f"token discovery source unavailable: {source}")
        for failure in token_discovery.get("dex_market_research", {}).get("source_failures", []):
            if isinstance(failure, dict):
                errors.append(
                    "DEX market research unavailable for "
                    f"{failure.get('chain_id')}:{failure.get('token_address')} "
                    f"({failure.get('error_type', 'UnknownError')})"
                )
    if company_domain_discovery:
        if company_domain_discovery.get("status") == "UNAVAILABLE":
            errors.append(
                "company-domain discovery failed: "
                f"{company_domain_discovery.get('error_type', 'UnknownError')}"
            )
        domain_failures = company_domain_discovery.get("domain_research", {}).get("fetch_failed_count", 0)
        if domain_failures:
            errors.append(f"company-domain first-party fetch failures: {domain_failures}")
        service_status_counts = company_domain_discovery.get("service_research", {}).get("source_status_counts", {})
        if service_status_counts.get("UNAVAILABLE", 0):
            errors.append(
                "company-domain service research unavailable for "
                f"{service_status_counts['UNAVAILABLE']} source checks"
            )
        contact_failures = company_domain_discovery.get("contact_research", {}).get("failures", [])
        if isinstance(contact_failures, int):
            contact_failure_count = contact_failures
        else:
            contact_failure_count = len(contact_failures) if contact_failures else 0
        if contact_failure_count:
            errors.append(f"company-domain contact research failures: {contact_failure_count}")
    if multichain_research:
        errors.extend(multichain_research.get("source_failures", []))
        gecko_status = multichain_research.get("geckoterminal_research", {}).get("status")
        if gecko_status == "UNAVAILABLE":
            errors.append("GeckoTerminal multichain research was unavailable")
    if contact_research and contact_research.get("failures"):
        errors.append(f"contact research failures: {contact_research['failures']}")
    result = {
        "run_status": "PARTIAL" if errors else "COMPLETED",
        "errors": errors,
        "discovery": {
            "totals": discovery.get("totals", {}),
            "stages": discovery.get("stages", {}),
            "errors": discovery.get("errors", []),
        },
        "token_discovery": token_discovery,
        "company_domain_discovery": company_domain_discovery,
        "multichain_research": multichain_research,
        "qualified_submission_count": len(qualified),
        "service_prospect_candidate_count": len(prospects),
        "service_prospect_company_count": len({
            item.get("company_id") for item in prospects if item.get("company_id")
        }),
        "opportunity_type_filter": getattr(args, "opportunity_type", None),
        "opportunity_type_counts": dict(sorted(opportunity_type_counts.items())),
        "persisted_service_prospect_opportunities": persisted_opportunities,
        "discovery_diagnostics": diagnostics,
        "contact_research": contact_research,
        "exports": exports,
        "outreach_sent": False,
        "outreach_authorized": False,
        "qualification_note": (
            "Qualified submissions passed the reviewed-evidence qualification gates. "
            "Service-prospect candidates are a separate research queue; they are not qualified submissions. "
            "They must never be presented as qualified submissions. Token market-gap prospects can auto-qualify "
            "without human approval when configured objective thresholds are met; a company-level "
            "prospect still requires first-party exact chain/address and company-role attribution. "
            "Token and pool observations are not attributed to an issuer without verified first-party identity evidence. "
            "Company activity observations are research candidates, not proof of service need or market weakness. "
            "Market-quality concerns require exact asset/venue metrics; HFT requires independent account and trading "
            "verification; payment-support absence is never inferred from silence. Full multichain token dossiers "
            "remain research-only until issuer and company relationships are verified."
        ),
    }
    if not args.export_prospects_jsonl:
        result["service_prospect_candidates"] = prospects
    if not args.export_qualified_jsonl:
        result["qualified_submissions"] = qualified
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.fail_on_error and errors:
        raise SystemExit(2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BD Master evidence-first prospect discovery")
    subparsers = parser.add_subparsers(dest="command")

    multichain = subparsers.add_parser(
        "multichain", help="Read-only multi-chain token discovery and DEX market snapshots",
    )
    multichain_commands = multichain.add_subparsers(dest="multichain_command", required=True)
    multichain_discover = multichain_commands.add_parser(
        "discover", help="Find token and project candidates from public market feeds",
    )
    multichain_discover.add_argument(
        "--network-ids", nargs="+", required=True,
        choices=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
            "eip155:10", "hyperliquid",
        ],
    )
    multichain_discover.add_argument("--profiles-only", action="store_true")

    multichain_research = multichain_commands.add_parser(
        "research",
        help="Join newly discovered token profiles to exact-address DEX market research; outputs an unqualified review queue",
    )
    multichain_research.add_argument(
        "--network-ids", nargs="+", required=True,
        choices=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
            "eip155:10", "hyperliquid",
        ],
    )
    multichain_research.add_argument("--profiles-only", action="store_true")
    multichain_research.add_argument("--include-geckoterminal", action="store_true",
                                     help="Merge GeckoTerminal new/trending pool candidates with DEX Screener profiles")
    multichain_research.add_argument("--gecko-max-networks", type=int, default=3,
                                     help="Maximum GeckoTerminal networks per run (1-3; respects public rate limits)")
    multichain_research.add_argument("--max-candidates", type=int, default=20,
                                     help="Maximum exact-token market lookups (1-50)")
    multichain_research.add_argument(
        "--export-dossiers-jsonl",
        help="Export source-attributed, unqualified prospect research dossiers as JSON Lines",
    )

    pool_discover = multichain_commands.add_parser(
        "pool-discover", help="Find new/trending DEX pools via GeckoTerminal public API",
    )
    pool_discover.add_argument(
        "--network-ids", nargs="+", required=True,
        choices=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos", "eip155:10",
        ],
    )
    pool_discover.add_argument("--include-trending", action="store_true")
    pool_discover.add_argument("--max-networks", type=int, default=3,
                               help="Bound public API calls; maximum 3 networks per invocation by default")

    multichain_snapshot = multichain_commands.add_parser(
        "snapshot", help="Collect an exact token's DEX pair observations; no qualification",
    )
    multichain_snapshot.add_argument(
        "--network-id", required=True,
        choices=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
            "eip155:10", "hyperliquid",
        ],
    )
    multichain_snapshot.add_argument("--asset-id", required=True)
    multichain_snapshot.add_argument("--db", default="bd_master.sqlite3")
    multichain_snapshot.add_argument("--dry-run", action="store_true")

    discover = subparsers.add_parser("discover", help="Fetch configured public RSS feeds")
    discover.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    discover.add_argument("--config", default="config/sources.toml")
    discover.add_argument("--db", default="bd_master.sqlite3")
    discover.add_argument("--dry-run", action="store_true")
    discover.add_argument("--fail-on-error", action="store_true", help="Exit non-zero if any feed is unavailable")

    web_search = subparsers.add_parser(
        "web-search-discovery",
        help="Find HFT/market-making and crypto-payment prospects using free DuckDuckGo search",
    )
    web_search.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    web_search.add_argument("--db", default="bd_master.sqlite3")
    web_search.add_argument("--limit", type=int, default=10,
                            help="Maximum results per search query (1–20)")
    web_search.add_argument("--max-queries", type=int, default=12,
                            help="Maximum number of targeted searches (1–12)")
    web_search.add_argument("--dry-run", action="store_true")
    web_search.add_argument("--fail-on-source-error", action="store_true")

    token_discovery = subparsers.add_parser(
        "token-discovery",
        help="Discover public token profiles, boosts, DEX pairs and newly indexed pools",
    )
    token_discovery.add_argument("--query", action="append", default=[],
                                 help="DEX Screener pair-search query; repeat as needed")
    token_discovery.add_argument("--cmc-query", action="append", default=[],
                                 help="CoinMarketCap Basic-tier DEX token-search query (requires CMC_API_KEY); repeat as needed")
    token_discovery.add_argument("--gecko-pages", type=int, default=0,
                                 help="GeckoTerminal pages to fetch (0 disables; 1–10 opt-in)")
    token_discovery.add_argument("--max-dex-market-candidates", type=int, default=20,
                                 help="Maximum exact-address DEX pair lookups (1–50)")
    token_discovery.add_argument("--max-project-research-candidates", type=int, default=20,
                                 help="Maximum projects to enrich from the persistent basket per run (1–20)")
    token_discovery.add_argument("--skip-dex-market-research", action="store_true",
                                 help="Skip exact-address DEX pool metric research")
    token_discovery.add_argument("--cex-orderbooks", action="store_true")
    token_discovery.add_argument(
        "--cex-slippage-trade-notional-quote",
        type=float,
        help="Optional explicit quote-currency trade notional for visible-book slippage estimates",
    )
    token_discovery.add_argument("--enable-cmc-api", action="store_true",
                                 help="Explicitly opt in to the CMC Basic API; requires CMC_API_KEY and terms review")
    token_discovery.add_argument("--enable-dextools-api", action="store_true",
                                 help="Explicitly opt in to the DEXTools API; requires DEXTOOLS_API_KEY and terms review")
    token_discovery.add_argument("--output", default=None,
                                 help="Optional JSON output path")
    token_discovery.add_argument("--overwrite", action="store_true",
                                 help="Explicitly replace an existing output file")
    token_discovery.add_argument("--db", default="bd_master.sqlite3",
                                 help="SQLite database used with --persist")
    token_discovery.add_argument("--persist", action="store_true",
                                 help="Save deduplicated token observations to the review-only queue")
    token_discovery.add_argument("--basket", action="store_true",
                                 help="Enrich up to 20 pending projects from the persistent SQLite basket; discover only when empty")
    token_discovery.add_argument("--fail-on-source-error", action="store_true")

    token_candidates = subparsers.add_parser(
        "token-candidates", help="List discovered token projects awaiting human review"
    )
    token_candidates.add_argument("--db", default="bd_master.sqlite3")
    token_candidates.add_argument("--limit", type=int, default=100)
    token_candidate_commands = token_candidates.add_subparsers(dest="token_candidate_command")
    token_candidate_list = token_candidate_commands.add_parser("list", help="List review-only token candidates")
    token_candidate_list.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    token_candidate_state = token_candidate_commands.add_parser("set-state", help="Record a human review decision")
    token_candidate_state.add_argument("candidate_id", type=int)
    token_candidate_state.add_argument("target_state", choices=["UNREVIEWED", "IN_REVIEW", "DISMISSED"])
    token_candidate_state.add_argument("--actor")
    token_candidate_state.add_argument("--notes")
    token_candidate_link = token_candidate_commands.add_parser("link-company", help="Link an IN_REVIEW token to an existing company by exact official domain")
    token_candidate_link.add_argument("candidate_id", type=int)
    token_candidate_link.add_argument("company_id")
    token_candidate_link.add_argument("--actor")
    token_candidate_link.add_argument("--notes", default="")
    token_candidate_research = token_candidate_commands.add_parser("research", help="Inspect an IN_REVIEW project's official website; persist review-only observations")
    token_candidate_research.add_argument("candidate_id", type=int)
    token_candidate_research.add_argument("--persist", action="store_true")
    token_candidate_observations = token_candidate_commands.add_parser("observations", help="List saved first-party project observations")
    token_candidate_observations.add_argument("--limit", type=int, default=100)

    review = subparsers.add_parser("review", help="Inspect and review stored discovery signals")
    review.add_argument("--db", default="bd_master.sqlite3")
    review_commands = review.add_subparsers(dest="review_command", required=True)

    listing = review_commands.add_parser("list", help="List queued signals")
    listing.add_argument("--state", choices=["NEW", "IN_REVIEW", "PROMOTED_TO_COMPANY", "DISMISSED"])
    listing.add_argument("--pipeline", choices=[p.value for p in Pipeline])

    export = review_commands.add_parser("export", help="Export queued signals to CSV")
    export.add_argument("destination")
    export.add_argument("--state", choices=["NEW", "IN_REVIEW", "PROMOTED_TO_COMPANY", "DISMISSED"])
    export.add_argument("--pipeline", choices=[p.value for p in Pipeline])

    state = review_commands.add_parser("set-state", help="Move a signal through the review workflow")
    state.add_argument("signal_id")
    state.add_argument("target_state", choices=["NEW", "IN_REVIEW", "DISMISSED"])
    state.add_argument("--actor", default=None)
    state.add_argument("--notes")

    promote = review_commands.add_parser("promote", help="Create a REVIEW_REQUIRED company from a reviewed signal")
    promote.add_argument("signal_id")
    promote.add_argument("--company-name", required=True)
    promote.add_argument("--website", required=True)
    promote.add_argument("--evidence-url", required=True)
    promote.add_argument("--evidence-excerpt", required=True)
    promote.add_argument("--actor", default=None)
    promote.add_argument("--country")

    evidence = subparsers.add_parser("evidence", help="Record source-backed evidence for one pipeline")
    evidence.add_argument("--db", default="bd_master.sqlite3")
    evidence_commands = evidence.add_subparsers(dest="evidence_command", required=True)
    evidence_add = evidence_commands.add_parser("add", help="Attach a claim and source excerpt to a company")
    evidence_add.add_argument("company_id")
    evidence_add.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    evidence_add.add_argument("--source-name", required=True)
    evidence_add.add_argument("--source-url", required=True)
    evidence_add.add_argument("--claim", choices=[
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_expansion_activity",
        "market_making_activity",
        "hft_activity",
        "cex_dex_liquidity_management",
        "payment_platform_or_checkout_activity",
        "institutional_or_professional_presence",
        "operational_business",
        "crypto_payment_product_or_infrastructure",
        "verified_payment_activity",
        "business_customer_or_merchant_focus",
        "commercial_capacity",
        "company_exchange_account_control",
        "verified_company_trading_activity",
        "retail_only_signal",
        "consumer_only_signal",
        "unsupported_entity",
    ], required=True)
    evidence_add.add_argument("--excerpt", required=True)
    evidence_add.add_argument("--confidence", type=float, default=0.5)
    evidence_add.add_argument("--actor", required=True)

    evidence_review = evidence_commands.add_parser(
        "review-independent",
        help="Attest to exact company attribution and source independence for HFT corroboration",
    )
    evidence_review.add_argument("company_id")
    evidence_review.add_argument("--pipeline", choices=[Pipeline.MARKET_MAKING_HFT.value], required=True)
    evidence_review.add_argument("--claim", choices=[
        "company_exchange_account_control", "verified_company_trading_activity",
    ], required=True)
    evidence_review.add_argument("--source-url", required=True)
    evidence_review.add_argument("--reviewer", default=None)
    evidence_review.add_argument("--confirm-company-attribution", action="store_true", required=True)
    evidence_review.add_argument("--confirm-claim-attribution", action="store_true", required=True)
    evidence_review.add_argument("--confirm-source-independence", action="store_true", required=True)
    evidence_review.add_argument("--notes", required=True)

    qualification = subparsers.add_parser("qualify", help="Run hard gates for one company and pipeline")
    qualification.add_argument("company_id")
    qualification.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    qualification.add_argument("--db", default="bd_master.sqlite3")
    qualification.add_argument("--actor", required=True)

    automated = subparsers.add_parser("decide", help="Evaluate and persist an autonomous qualification decision from source-backed JSON")
    automated.add_argument("input", help="Path to JSON containing company_id, pipeline, and explicit commercial_metrics; hard checks and evidence are read from the reviewed database")
    automated.add_argument("--db", default="bd_master.sqlite3")
    automated.add_argument("--actor", default="automation")

    metric_parser = subparsers.add_parser(
        "metric",
        help="Add or list explicit reviewed commercial metric observations",
    )
    metric_commands = metric_parser.add_subparsers(dest="metric_command", required=True)
    metric_add = metric_commands.add_parser("add", help="Store one reviewed metric observation")
    metric_add.add_argument("company_id")
    metric_add.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    metric_add.add_argument("--name", required=True)
    metric_add.add_argument("--value", type=float, required=True)
    metric_add.add_argument("--source-url", required=True)
    metric_add.add_argument("--observed-at", required=True)
    metric_add.add_argument("--method", required=True)
    metric_add.add_argument("--reviewer", default=None)
    metric_add.add_argument("--db", default="bd_master.sqlite3")
    metric_list = metric_commands.add_parser("list", help="List latest reviewed metrics for one pipeline")
    metric_list.add_argument("company_id")
    metric_list.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    metric_list.add_argument("--db", default="bd_master.sqlite3")
    metric_review = metric_commands.add_parser(
        "review-payment-claim",
        help="Approve or reject one extracted first-party payment claim; approval requires explicit reviewer scoring",
    )
    metric_review.add_argument("company_id")
    metric_review.add_argument("claim_id", type=int)
    metric_review.add_argument("--decision", choices=["APPROVE_AS_METRIC", "REJECT"], required=True)
    metric_review.add_argument("--reviewer", default=None)
    metric_review.add_argument("--name", choices=["payment_activity", "crypto_payment_fit", "expansion_and_adoption"])
    metric_review.add_argument("--value", type=float)
    metric_review.add_argument("--evidence-claim", choices=[
        "crypto_payment_product_or_infrastructure", "business_customer_or_merchant_focus",
    ])
    metric_review.add_argument("--observed-at")
    metric_review.add_argument("--method")
    metric_review.add_argument("--evidence-confidence", type=float)
    metric_review.add_argument("--notes", default="")
    metric_review.add_argument("--db", default="bd_master.sqlite3")

    evaluate = subparsers.add_parser(
        "evaluate-ready",
        help="Evaluate all companies using only reviewed evidence and stored reviewed metrics",
    )
    evaluate.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    evaluate.add_argument("--db", default="bd_master.sqlite3")
    evaluate.add_argument("--actor", default="scheduled_qualification")
    evaluate.add_argument(
        "--fail-on-error", action="store_true",
        help="Exit non-zero if any company/pipeline evaluation fails",
    )

    portfolio = subparsers.add_parser(
        "portfolio-readiness",
        help="Report evidence gaps and latest qualification submissions across companies",
    )
    portfolio.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    portfolio.add_argument("--db", default="bd_master.sqlite3")

    reviewed_decision = subparsers.add_parser(
        "decide-reviewed",
        help="Qualify using only human-reviewed, pipeline-scoped evidence already in the database",
    )
    reviewed_decision.add_argument("company_id")
    reviewed_decision.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    reviewed_decision.add_argument("--metrics", required=True,
                                   help="JSON object of explicit commercial metrics and provenance")
    reviewed_decision.add_argument("--db", default="bd_master.sqlite3")
    reviewed_decision.add_argument("--actor", default="reviewed_evidence_automation")

    readiness = subparsers.add_parser(
        "qualification-readiness",
        help="Report missing or stale evidence and preview qualification without persisting",
    )
    readiness.add_argument("company_id")
    readiness.add_argument("--pipeline", choices=[p.value for p in Pipeline], required=True)
    readiness.add_argument("--metrics", help="Optional JSON object of explicit commercial metrics and provenance")
    readiness.add_argument("--db", default="bd_master.sqlite3")

    identity_scan = subparsers.add_parser("link-discovery-signals", help="Find exact article/company identity match candidates without linking signals")
    identity_scan.add_argument("--db", default="bd_master.sqlite3")
    identity_scan.add_argument("--actor", default="identity_matching_automation")

    identity_list = subparsers.add_parser("identity-matches", help="List unreviewed article/company identity match candidates")
    identity_list.add_argument("--db", default="bd_master.sqlite3")

    identity_activity_scan = subparsers.add_parser("corroborate-identity-matches", help="Combine exact identity and activity-language candidates without qualification")
    identity_activity_scan.add_argument("--db", default="bd_master.sqlite3")
    identity_activity_scan.add_argument("--actor", default="identity_activity_automation")

    identity_activity_list = subparsers.add_parser("identity-activity-candidates", help="List unreviewed identity/activity convergence candidates")
    identity_activity_list.add_argument("--db", default="bd_master.sqlite3")

    cycle = subparsers.add_parser("run-cycle", help="Coordinate discovery and candidate matching; dry-run unless --persist is supplied")
    cycle.add_argument("--db", default="bd_master.sqlite3")
    cycle.add_argument("--config", default="config/sources.toml")
    cycle.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    cycle.add_argument("--persist", action="store_true", help="Persist discovery and unreviewed candidate records; also persist reviewed-evidence decisions when --evaluate-reviewed is set")
    cycle.add_argument("--evaluate-reviewed", action="store_true", help="Evaluate companies using only previously reviewed evidence and reviewed commercial metrics; dry-run previews unless --persist is also set")
    cycle.add_argument("--max-research-companies", type=int, default=10, help="Maximum matched registered companies to research per cycle (1–50)")
    cycle.add_argument("--max-corroboration-articles", type=int, default=5, help="Maximum linked Crypto Payments articles to inspect per company (1–20)")
    cycle.add_argument("--actor", default="pipeline_automation")
    cycle.add_argument("--qualified-only", action="store_true", help="Return only the latest qualified leads; suppress internal candidate and research details")
    cycle.add_argument("--autonomous", action="store_true", help="Run discovery, signed evidence promotion, automated scoring and qualification without a human-review gate")
    cycle.add_argument("--fail-on-error", action="store_true", help="Exit non-zero after emitting the complete run report if any pipeline stage records an error")

    lead_run = subparsers.add_parser(
        "lead-run",
        help="Run bounded discovery, research service-fit prospects, and export owner-ready lead files",
    )
    lead_run.add_argument("--db", default="bd_master.sqlite3")
    lead_run.add_argument("--config", default="config/sources.toml")
    lead_run.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    lead_run.add_argument(
        "--opportunity-type",
        choices=["hft", "market_making", "cex_dex_liquidity", "crypto_payments_integration"],
        help="Limit the prospect handoff to one opportunity type; qualified submissions remain pipeline-scoped",
    )
    lead_run.add_argument("--actor", default="lead_run")
    lead_run.add_argument("--max-research-companies", type=int, default=10)
    lead_run.add_argument("--max-corroboration-articles", type=int, default=5)
    lead_run.add_argument("--evaluate-reviewed", action="store_true")
    lead_run.add_argument("--research-contacts", action="store_true")
    lead_run.add_argument("--max-contact-companies", type=int, default=10)
    lead_run.add_argument("--skip-company-domain-discovery", dest="include_company_domain_discovery",
                          action="store_false", default=True,
                          help="Skip free DuckDuckGo company-domain discovery and first-party service research")
    lead_run.add_argument("--company-domain-pipeline", choices=[p.value for p in Pipeline],
                          help="Optionally restrict company-domain research; default searches both service pipelines")
    lead_run.add_argument("--company-domain-max-candidates", type=int, default=50,
                          help="Maximum unreviewed company domains to research (1–50)")
    lead_run.add_argument("--company-domain-max-queries", type=int, default=6,
                          help="Bounded free web-search query count (1–12)")
    lead_run.add_argument("--company-domain-search-results-per-query", type=int, default=10,
                          help="Maximum DuckDuckGo results per query (1–20)")
    lead_run.add_argument("--export-company-domain-prospects-json",
                          help="Optional JSON export for web-discovered company-domain prospects")
    lead_run.add_argument("--export-company-domain-prospects-csv",
                          help="Optional CSV export for web-discovered company-domain prospects")
    lead_run.add_argument("--skip-token-discovery", dest="include_token_discovery", action="store_false", default=True,
                          help="Skip the bounded token-to-company discovery and attribution stage")
    lead_run.add_argument("--token-discovery-gecko-pages", type=int, default=0,
                          help="GeckoTerminal pages (0 disables the beta API pending API-terms review; 1–10 opt-in)")
    lead_run.add_argument("--token-discovery-max-attribution-seeds", type=int, default=20,
                          help="Maximum token-derived company attribution hypotheses (1–100)")
    lead_run.add_argument("--token-discovery-max-dex-market-candidates", type=int, default=20,
                          help="Maximum exact-address DEX pair lookups (1–50)")
    lead_run.add_argument("--skip-token-discovery-cex-orderbooks", action="store_true",
                          help="Skip bounded public CEX order-book context (included by default; ticker-only mappings cannot qualify)")
    lead_run.add_argument(
        "--token-discovery-cex-slippage-trade-notional-quote",
        type=float,
        help="Optional explicit quote-currency trade notional for visible-book slippage estimates",
    )
    lead_run.add_argument("--token-discovery-enable-cmc-api", action="store_true",
                          help="Explicitly enable CMC Basic API when a free-tier key is configured and terms are accepted")
    lead_run.add_argument("--token-discovery-enable-dextools-api", action="store_true",
                          help="Explicitly enable DEXTools API when a permitted free-tier key is configured")
    lead_run.add_argument("--export-token-research-json",
                          help="Optional JSON export for multi-source token and attributed-company research")
    lead_run.add_argument("--export-token-company-prospects-csv",
                          help="Optional CSV export for first-party attributed company prospects")
    lead_run.add_argument("--skip-multichain", dest="include_multichain", action="store_false", default=True,
                          help="Skip the optional full multichain dossier stage; exact-address market observations remain in token-discovery")
    lead_run.add_argument(
        "--multichain-network-ids", nargs="+",
        choices=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
            "eip155:10", "hyperliquid",
        ],
        default=[
            "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
            "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
            "eip155:10", "hyperliquid",
        ],
        help="Bounded priority networks for DEX Screener token discovery",
    )
    lead_run.add_argument("--multichain-max-candidates", type=int, default=10,
                          help="Maximum exact-address DEX market research dossiers (1–50)")
    lead_run.add_argument("--multichain-include-geckoterminal", action="store_true",
                          help="Opt in to GeckoTerminal beta pool discovery (free public API; terms review remains required)")
    lead_run.add_argument("--export-multichain-dossiers-jsonl",
                          help="Optional JSONL export for unqualified token research dossiers")
    lead_run.add_argument("--export-prospects-jsonl")
    lead_run.add_argument("--export-qualified-jsonl")
    lead_run.add_argument("--fail-on-error", action="store_true")

    new_domains = subparsers.add_parser(
        "new-company-domains",
        help="Find unregistered company domains from stored signals or free web search",
    )
    new_domains.add_argument("action", choices=["scan", "list", "web-search"])
    new_domains.add_argument("--db", default="bd_master.sqlite3")
    new_domains.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    new_domains.add_argument("--persist", action="store_true",
                             help="Save review-only candidates (scan only)")
    new_domains.add_argument("--actor", default="new_company_discovery")
    new_domains.add_argument("--max-queries", type=int, default=6, help="Bounded web-search query count (web-search only)")
    new_domains.add_argument("--limit", type=int, default=10, help="Maximum results per web-search query (1–20)")

    new_domain_research = subparsers.add_parser(
        "research-new-company-domain",
        help="Fetch one persisted candidate's public homepage as an unreviewed observation",
    )
    new_domain_research.add_argument("candidate_id", type=int)
    new_domain_research.add_argument("--db", default="bd_master.sqlite3")
    new_domain_research.add_argument("--persist", action="store_true",
                                     help="Save the page as a non-qualifying observation")
    new_domain_research.add_argument("--actor", default="new_company_research")

    company_service_research = subparsers.add_parser(
        "research-company-services",
        help="Assess registered companies for first-party HFT, liquidity and crypto-payment opportunities",
    )
    company_service_research.add_argument("--db", default="bd_master.sqlite3")
    company_service_research.add_argument("--limit", type=int, default=50)
    company_service_research.add_argument("--output", help="Optional JSON report path")
    company_service_research.add_argument("--csv", help="Optional spreadsheet-friendly CSV path")

    discovered_domain_research = subparsers.add_parser(
        "research-discovered-company-domains",
        help="Research unreviewed first-party JSON-LD company identities without registering them",
    )
    discovered_domain_research.add_argument("--db", default="bd_master.sqlite3")
    discovered_domain_research.add_argument("--limit", type=int, default=50)
    discovered_domain_research.add_argument("--output", help="Optional JSON report path")
    discovered_domain_research.add_argument("--csv", help="Optional spreadsheet-friendly CSV path")
    discovered_domain_research.add_argument("--research-domains", action="store_true", help="Fetch all bounded unreviewed domain candidates before building the report")
    discovered_domain_research.add_argument("--web-search", action="store_true", help="Run free DuckDuckGo domain discovery before first-party research")
    discovered_domain_research.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    discovered_domain_research.add_argument("--max-queries", type=int, default=6, help="Bounded DuckDuckGo query count (1–12)")
    discovered_domain_research.add_argument("--search-results-per-query", type=int, default=10, help="DuckDuckGo result bound per query (1–20)")
    discovered_domain_research.add_argument("--persist", action="store_true", help="Persist homepage observations and identity candidates; required with --research-domains")

    verification_list = subparsers.add_parser(
        "first-party-verifications",
        help="List persisted first-party source/identity assessments (always non-qualifying)",
    )
    verification_list.add_argument("company_id")
    verification_list.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    verification_list.add_argument("--db", default="bd_master.sqlite3")

    verification_review = subparsers.add_parser(
        "review-first-party-verification",
        help="Approve or reject a verified first-party assessment; approval creates pipeline-scoped evidence only",
    )
    verification_review.add_argument("company_id")
    verification_review.add_argument("assessment_id", type=int)
    verification_review.add_argument("--decision", choices=["APPROVE_AS_EVIDENCE", "REJECT"], required=True)
    verification_review.add_argument("--reviewer", default=None)
    verification_review.add_argument("--confirm-source-identity", action="store_true")
    verification_review.add_argument("--confirm-claim-attribution", action="store_true")
    verification_review.add_argument("--notes", default="")
    verification_review.add_argument("--db", default="bd_master.sqlite3")

    submissions = subparsers.add_parser("submissions", help="List latest automatically qualified leads")
    submissions.add_argument("--db", default="bd_master.sqlite3")
    submissions.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    submissions.add_argument("--export-csv", help="Write the latest qualified internal submissions to this CSV path")
    submissions.add_argument("--export-jsonl", help="Write complete qualified lead records as JSON Lines")

    service_prospects = subparsers.add_parser(
        "service-prospects",
        help="List evidence-backed prospects matched to BD Master's three services",
    )
    service_prospects.add_argument("--db", default="bd_master.sqlite3")
    service_prospects.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    service_prospects.add_argument("--opportunity-type", choices=["hft", "market_making", "cex_dex_liquidity", "crypto_payments_integration"])
    service_prospects.add_argument("--export-csv", help="Export service-specific prospect candidates to CSV")
    service_prospects.add_argument("--export-jsonl", help="Export one service-specific prospect opportunity per JSON Lines row")
    service_prospects.add_argument("--research-contacts", action="store_true", help="Fetch one official team page per eligible company and save unreviewed public contact candidates")
    service_prospects.add_argument("--max-contact-companies", type=int, default=10, help="Maximum unique companies for optional contact research (1-50)")
    service_prospects.add_argument("--fail-on-error", action="store_true", help="Exit non-zero after emitting the report if prospect evaluation or contact research has errors")

    commercial = subparsers.add_parser(
        "commercial-intelligence",
        help="Research founders, service owners and public contact routes",
    )
    commercial_commands = commercial.add_subparsers(dest="commercial_command", required=True)
    people_research = commercial_commands.add_parser(
        "research-people", help="Inspect up to five linked official team/founder pages and persist unreviewed candidates",
    )
    people_research.add_argument("company_id")
    people_research.add_argument("--service", choices=[
        "hft-market-making", "cex-dex-liquidity-management", "crypto-payment-infrastructure",
    ])
    people_research.add_argument("--max-pages", type=int, default=5)
    people_research.add_argument("--search-fallback", action="store_true",
                                 help="Use free search only to locate additional same-site official pages; snippets are never evidence")
    people_research.add_argument("--db", default="bd_master.sqlite3")
    people_research.add_argument("--fail-on-error", action="store_true")
    person_history = commercial_commands.add_parser(
        "person-history", help="List all source-backed positions linked to one exact public-profile identity",
    )
    person_history.add_argument("identity_key", help="Use the profile:<URL> key shown in the people research record")
    person_history.add_argument("--db", default="bd_master.sqlite3")
    github_research = commercial_commands.add_parser(
        "github-research", help="Inspect public GitHub repositories linked from the verified official homepage",
    )
    github_research.add_argument("company_id")
    github_research.add_argument("--max-repos", type=int, default=5)
    github_research.add_argument("--max-contributors", type=int, default=10)
    github_research.add_argument("--max-releases", type=int, default=5)
    github_research.add_argument("--db", default="bd_master.sqlite3")
    contact_discover = commercial_commands.add_parser(
        "contact-discover", help="Discover public business contact routes from official company pages",
    )
    contact_discover.add_argument("company_id")
    contact_discover.add_argument("--max-pages", type=int, default=3)
    contact_discover.add_argument("--db", default="bd_master.sqlite3")
    contact_discover.add_argument("--fail-on-error", action="store_true")
    for action, help_text in (
        ("people-list", "List unreviewed service-specific people candidates"),
        ("github-list", "List raw public GitHub ecosystem observations"),
        ("contact-list", "List public business contact-channel candidates"),
        ("signal-list", "List interpreted commercial signal candidates"),
        ("provider-list", "List existing-provider candidates"),
    ):
        item = commercial_commands.add_parser(action, help=help_text)
        item.add_argument("company_id")
        item.add_argument("--service", choices=[
            "hft-market-making", "cex-dex-liquidity-management", "crypto-payment-infrastructure",
        ])
        item.add_argument("--db", default="bd_master.sqlite3")
    brief_export = commercial_commands.add_parser(
        "export-brief", help="Export an evidence-linked analyst brief for one company without overwriting files",
    )
    brief_export.add_argument("company_id")
    brief_export.add_argument("--output", required=True)
    brief_export.add_argument("--db", default="bd_master.sqlite3")
    for action, help_text in (
        ("signal-add", "Persist a commercial signal candidate from a JSON file"),
        ("provider-add", "Persist an existing-provider candidate from a JSON file"),
        ("contact-add", "Persist an explicitly published public contact channel from a JSON file"),
    ):
        item = commercial_commands.add_parser(action, help=help_text)
        item.add_argument("json_file")
        item.add_argument("--db", default="bd_master.sqlite3")

    research = subparsers.add_parser("research", help="Inspect one explicitly supplied first-party company page")
    research.add_argument("company_id")
    research.add_argument("--db", default="bd_master.sqlite3")
    research_commands = research.add_subparsers(dest="research_command", required=True)
    hft_fetch = research_commands.add_parser("hft-fetch", help="Fetch one official company page, extract HFT activity language, and persist a non-qualifying assessment")
    hft_fetch.add_argument("--url", required=True, help="Explicit HTTPS page URL on the company's official domain")
    hft_fetch.add_argument("--purpose", choices=["company", "product", "institutional", "team", "leadership"], required=True)
    hft_fetch.add_argument("--max-findings", type=int, default=20, help="Maximum keyword findings (1–100)")
    hft_fetch.add_argument("--actor", default="research_automation")
    research_commands.add_parser("hft-assessments", help="List stored unreviewed HFT activity assessments")
    hft_verify = research_commands.add_parser(
        "hft-verify",
        help="Fetch and verify a first-party HFT page for explicit claims; persist a review-required assessment",
    )
    hft_verify.add_argument("--url", required=True, help="Explicit HTTPS page URL on the company's official domain")
    hft_verify.add_argument("--purpose", choices=["company", "product", "institutional", "team", "leadership"], required=True)
    hft_verify.add_argument("--actor", default="first_party_verifier")
    hft_market = research_commands.add_parser(
        "hft-market-snapshot",
        help="Fetch read-only Binance market context for a symbol explicitly attributed on a fresh official company page",
    )
    hft_market.add_argument("--symbol", required=True, help="Exact uppercase Binance symbol from reviewed official-domain evidence")
    hft_market.add_argument("--persist", action="store_true", help="Save the raw snapshot as unreviewed, non-qualifying context")
    hft_market.add_argument("--actor", default="market_data_research")
    research_commands.add_parser(
        "hft-market-observations",
        help="List saved non-qualifying HFT market snapshots",
    )
    research_commands.add_parser(
        "hft-market-trend",
        help="Summarize sufficient multi-day HFT exchange context without generating qualification metrics",
    )
    payments_fetch = research_commands.add_parser("payments-fetch", help="Fetch one official company page, extract crypto-payment language, and persist a non-qualifying assessment")
    payments_fetch.add_argument("--url", required=True, help="Explicit HTTPS page URL on the company's official domain")
    payments_fetch.add_argument("--purpose", choices=["company", "product", "institutional", "team", "leadership"], required=True)
    payments_fetch.add_argument("--max-findings", type=int, default=20, help="Maximum keyword findings (1–100)")
    payments_fetch.add_argument("--actor", default="research_automation")
    payment_claims_fetch = research_commands.add_parser(
        "payment-metric-claims-fetch",
        help="Fetch one official payment/product page and extract explicit numeric claims as unreviewed candidates",
    )
    payment_claims_fetch.add_argument("--url", required=True, help="Explicit HTTPS page URL on the company's official domain")
    payment_claims_fetch.add_argument("--purpose", choices=["company", "product", "institutional"], required=True)
    payment_claims_fetch.add_argument("--max-claims", type=int, default=30, help="Maximum explicit numeric claims (1–100)")
    payment_claims_fetch.add_argument("--actor", default="research_automation")
    research_commands.add_parser(
        "payment-metric-claims",
        help="List stored unreviewed, non-qualifying payment metric claims",
    )
    hft_corroborate = research_commands.add_parser(
        "hft-corroborate",
        help="Fetch linked public articles and assess HFT activity attribution and source independence",
    )
    hft_corroborate.add_argument("--max-articles", type=int, default=5, help="Maximum linked articles to inspect (1–20)")
    hft_corroborate.add_argument("--persist", action="store_true", help="Persist immutable unreviewed external candidates")
    hft_corroborate.add_argument("--actor", default="research_automation")
    research_commands.add_parser(
        "hft-corroboration",
        help="List stored immutable HFT external corroboration candidates",
    )
    hft_review = research_commands.add_parser(
        "hft-review-corroboration",
        help="Approve or reject one HFT article candidate; approval requires explicit attribution and publisher-independence attestation",
    )
    hft_review.add_argument("corroboration_id", type=int)
    hft_review.add_argument("--decision", choices=["APPROVE_AS_EVIDENCE", "REJECT"], required=True)
    hft_review.add_argument("--reviewer", default=None)
    hft_review.add_argument("--claim-category", choices=[
        "MARKET_MAKING", "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING",
        "INSTITUTIONAL_MARKET_ACTIVITY",
    ])
    hft_review.add_argument("--metric-name", choices=[
        "liquidity_and_trading_activity", "market_quality_need", "professional_maturity",
    ])
    hft_review.add_argument("--metric-value", type=float)
    hft_review.add_argument("--method")
    hft_review.add_argument("--evidence-confidence", type=float)
    hft_review.add_argument("--confirm-company-attribution", action="store_true")
    hft_review.add_argument("--confirm-activity-claim-attribution", action="store_true")
    hft_review.add_argument("--confirm-independent-publisher", action="store_true")
    hft_review.add_argument("--notes", default="")
    payment_corroborate = research_commands.add_parser(
        "payment-corroborate",
        help="Fetch linked public articles and compare explicit payment claims against first-party claims",
    )
    payment_corroborate.add_argument("--max-articles", type=int, default=5, help="Maximum linked articles to inspect (1–20)")
    payment_corroborate.add_argument("--persist", action="store_true", help="Persist unreviewed external corroboration candidates")
    payment_corroborate.add_argument("--actor", default="research_automation")
    research_commands.add_parser(
        "payment-corroboration",
        help="List stored external payment corroboration candidates",
    )
    corroborate = research_commands.add_parser("corroborate-signals", help="Match linked RSS discovery signals to activity claims")
    corroborate.add_argument("--actor", default="research_automation")
    research_commands.add_parser("corroboration", help="List stored independent corroboration candidates")

    research_fetch = research_commands.add_parser("fetch", help="Fetch one official company, product, institutional, team, or leadership page")
    research_fetch.add_argument("--url", required=True, help="Explicit HTTPS page URL on the company's official domain")
    research_fetch.add_argument("--purpose", choices=["company", "product", "institutional", "team", "leadership", "issuer_asset_registry", "reserve_transparency", "redemption"], required=True)
    research_links = research_commands.add_parser("discover-links", help="Find likely research-page links on the one recorded official homepage")
    research_links.add_argument("--max-candidates", type=int, default=30, help="Maximum candidates per category (1–50)")
    people_fetch = research_commands.add_parser(
        "people-fetch", help="Extract explicit public Person JSON-LD from one official team/leadership page"
    )
    people_fetch.add_argument("--url", required=True, help="Exact same-site HTTPS team or leadership page URL")
    people_fetch.add_argument("--persist", action="store_true", help="Persist results as unreviewed candidates, never as contacts")
    people_fetch.add_argument("--actor", default="research_automation")
    research_commands.add_parser(
        "people-candidates", help="List unreviewed public decision-maker candidates"
    )
    research_pages = research_commands.add_parser("pages", help="List stored unreviewed first-party research observations")
    research_pages.add_argument("--purpose", choices=["issuer_asset_registry", "reserve_transparency", "redemption"])

    contacts = subparsers.add_parser("contact", help="Record or list publicly sourced decision-makers")
    contacts.add_argument("--db", default="bd_master.sqlite3")
    contact_commands = contacts.add_subparsers(dest="contact_command", required=True)
    contact_add = contact_commands.add_parser("add", help="Add a publicly listed professional contact")
    contact_add.add_argument("company_id")
    contact_add.add_argument("--full-name", required=True)
    contact_add.add_argument("--role", required=True)
    contact_add.add_argument("--source-url", required=True)
    contact_add.add_argument("--email", help="Only supply when explicitly published at the source URL")
    contact_add.add_argument("--actor", required=True)
    contact_list = contact_commands.add_parser("list", help="List contacts for a company")
    contact_list.add_argument("company_id")
    contact_review = contact_commands.add_parser(
        "review-candidate", help="Explicitly approve a public candidate as a contact or reject it"
    )
    contact_review.add_argument("company_id")
    contact_review.add_argument("candidate_id", type=int)
    contact_review.add_argument("--decision", choices=["APPROVE_AS_CONTACT", "REJECT"], required=True)
    contact_review.add_argument("--actor", default=None)
    contact_review.add_argument("--notes", default="")

    db_backup = subparsers.add_parser(
        "db-backup",
        help="Create and verify a consistent SQLite online backup",
    )
    db_backup.add_argument("--db", default="bd_master.sqlite3")
    db_backup.add_argument("--destination", required=True)
    db_backup.add_argument("--encrypt", action="store_true", help="Encrypt the backup with GPG AES-256; passphrase comes from BD_MASTER_BACKUP_PASSPHRASE")

    db_upload = subparsers.add_parser(
        "db-backup-upload", help="Upload a GPG-encrypted backup to S3 and verify the remote object",
    )
    db_upload.add_argument("--backup", required=True)
    db_upload.add_argument("--destination", required=True, help="Exact s3://bucket/key destination")
    db_upload.add_argument("--kms-key-id", default=None, help="Optional AWS KMS key ID or ARN; otherwise use SSE-S3")
    db_upload.add_argument("--minimum-retention-days", type=int, default=30)

    db_download = subparsers.add_parser(
        "db-backup-download", help="Download and verify an encrypted backup from S3",
    )
    db_download.add_argument("--source", required=True, help="Exact s3://bucket/key source")
    db_download.add_argument("--destination", required=True, help="Local .gpg destination")
    db_download.add_argument("--overwrite", action="store_true", help="Explicitly replace an existing local file")
    db_download.add_argument("--minimum-retention-days", type=int, default=30)

    db_protection = subparsers.add_parser(
        "db-backup-protection-check",
        help="Read-only check for S3 versioning and immutable COMPLIANCE retention",
    )
    db_protection.add_argument("--bucket", required=True)
    db_protection.add_argument("--minimum-retention-days", type=int, default=30)

    audit_delivery = subparsers.add_parser(
        "audit-outbox-deliver",
        help="Deliver immutable reviewer audit events to the separately administered S3 Object Lock sink",
    )
    audit_delivery.add_argument("--db", default="bd_master.sqlite3")
    audit_delivery.add_argument("--destination", required=True, help="Dedicated s3://bucket/prefix in the independent audit account")
    audit_delivery.add_argument("--kms-key-arn", required=True, help="KMS key ARN owned by the independent audit account")
    audit_delivery.add_argument("--application-account-id", required=True)
    audit_delivery.add_argument("--audit-bucket-owner-account-id", required=True)
    audit_delivery.add_argument("--minimum-retention-days", type=int, required=True)
    audit_delivery.add_argument("--worker-id", required=True)
    audit_delivery.add_argument("--limit", type=int, default=25)
    audit_delivery.add_argument("--lease-seconds", type=int, default=120)
    audit_delivery.add_argument("--max-attempts", type=int, default=8)

    db_check = subparsers.add_parser(
        "db-check",
        help="Verify SQLite integrity and foreign-key consistency",
    )
    db_check.add_argument("--db", default="bd_master.sqlite3")

    db_prune = subparsers.add_parser(
        "db-backup-prune", help="Preview or apply encrypted backup retention",
    )
    db_prune.add_argument("--directory", required=True)
    db_prune.add_argument("--prefix", default="bd-master-")
    db_prune.add_argument("--suffix", default=".sqlite3.gpg")
    db_prune.add_argument("--retain-days", type=int, default=30)
    db_prune.add_argument("--keep-latest", type=int, default=7)
    db_prune.add_argument("--apply", action="store_true", help="Actually delete expired matching backup files; default is preview only")

    db_restore = subparsers.add_parser(
        "db-restore", help="Decrypt, verify, and restore an encrypted SQLite backup",
    )
    db_restore.add_argument("--backup", required=True)
    db_restore.add_argument("--destination", required=True)
    db_restore.add_argument("--overwrite", action="store_true", help="Explicitly replace an existing destination database")

    return parser


def normalize_argv(argv: list[str]) -> list[str]:
    """Keep legacy discovery flags working without an explicit subcommand."""
    normalized = list(argv)
    if not normalized or normalized[0].startswith("-"):
        normalized.insert(0, "discover")
    return normalized


def _run_commercial_intelligence(args) -> None:
    repo = _repository(args)
    command = args.commercial_command
    if command == "export-brief":
        from bd_master.exports.commercial_intelligence import export_commercial_intelligence_brief
        result = export_commercial_intelligence_brief(repo, args.company_id, args.output)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    if command == "contact-discover":
        if not 1 <= args.max_pages <= 5:
            raise ValueError("--max-pages must be between 1 and 5")
        company = repo.get_company(args.company_id)
        if not company.get("website"):
            raise ValueError("Company has no recorded official website")
        report = discover_company_contact_channels(
            official_website=company["website"],
            company_name=company["name"],
            max_pages=args.max_pages,
        )
        saved = repo.save_contact_channel_candidates(
            args.company_id, report["candidates"], actor="research_automation",
        )
        report["persisted_candidates"] = saved
        report["persisted"] = True
        if args.fail_on_error and report["errors"]:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            raise SystemExit(2)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    if command == "github-research":
        company = repo.get_company(args.company_id)
        if not company.get("website"):
            raise ValueError("Company has no recorded official website")
        if not (1 <= args.max_repos <= 10 and 1 <= args.max_contributors <= 20
                and 1 <= args.max_releases <= 10):
            raise ValueError("GitHub research limits exceed the bounded policy")
        homepage = inspect_first_party_page(
            official_website=company["website"],
            page_url=company["website"],
            purpose="company",
        )
        report = discover_github_ecosystem(
            official_website=company["website"],
            homepage_page=homepage,
            max_repos=args.max_repos,
            max_contributors=args.max_contributors,
            max_releases=args.max_releases,
        )
        persisted = repo.save_github_ecosystem_observation(args.company_id, report)
        report["persisted_observations"] = persisted
        report["persisted"] = True
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    if command == "research-people":
        if not 1 <= args.max_pages <= 5:
            raise ValueError("--max-pages must be between 1 and 5")
        company = repo.get_company(args.company_id)
        if not company.get("website"):
            raise ValueError("Company has no recorded official website")
        report = discover_company_people(
            official_website=company["website"],
            company_name=company["name"],
            max_pages=args.max_pages,
            search_fallback=args.search_fallback,
        )
        groups = {}
        for candidate in report["people_candidates"]:
            service_id = candidate["service_id"]
            if args.service and service_id != args.service:
                continue
            groups.setdefault(service_id, []).append(candidate)
        saved = 0
        for service_id, candidates in groups.items():
            saved += repo.save_person_relationship_candidates(
                args.company_id, service_id, candidates, actor="research_automation",
            )
        report["persisted_candidates"] = saved
        report["persisted"] = True
        report["service_filter"] = args.service
        if args.fail_on_error and report["errors"]:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            raise SystemExit(2)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    if command == "person-history":
        records = repo.list_person_position_history(args.identity_key)
        print(json.dumps({"identity_key": args.identity_key, "count": len(records),
                          "positions": records, "qualification_effect": "NONE"}, indent=2,
                         ensure_ascii=False))
        return

    list_methods = {
        "people-list": "list_person_relationship_candidates",
        "github-list": "list_github_ecosystem_observations",
        "contact-list": "list_contact_channel_candidates",
        "signal-list": "list_commercial_signal_candidates",
        "provider-list": "list_provider_relationship_candidates",
    }
    if command in list_methods:
        method = getattr(repo, list_methods[command])
        if args.service and command == "people-list":
            records = method(args.company_id, args.service)
        else:
            records = method(args.company_id)
        print(json.dumps({"company_id": args.company_id, "count": len(records),
                          "records": records, "qualification_effect": "NONE"}, indent=2,
                         ensure_ascii=False))
        return

    with open(args.json_file, "r", encoding="utf-8") as handle:
        candidate = json.load(handle)
    if command == "signal-add":
        result = {"signal_record_id": repo.save_commercial_signal_candidate(candidate)}
    elif command == "provider-add":
        result = {"provider_id": repo.save_provider_relationship_candidate(candidate)}
    elif command == "contact-add":
        if not isinstance(candidate, dict) or not isinstance(candidate.get("company_id"), str):
            raise ValueError("Contact-channel JSON must include company_id")
        channels = candidate.get("channels")
        if not isinstance(channels, list):
            channels = [candidate]
        result = {"inserted": repo.save_contact_channel_candidates(candidate["company_id"], channels)}
    else:
        raise ValueError("Unsupported commercial-intelligence command")
    result.update({"persisted": True, "qualification_effect": "NONE", "outreach_sent": False})
    print(json.dumps(result, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(normalize_argv(sys.argv[1:] if argv is None else argv))
    if args.command == "multichain":
        _run_multichain(args)
    elif args.command == "discover":
        _run_discovery(args)
    elif args.command == "web-search-discovery":
        if not 1 <= args.limit <= 20 or not 1 <= args.max_queries <= 12:
            parser.error("--limit must be 1–20 and --max-queries must be 1–12")
        _run_web_search_discovery(args)
    elif args.command == "review":
        _run_review(args)
    elif args.command == "evidence":
        _run_evidence(args)
    elif args.command == "qualify":
        _run_qualification(args)
    elif args.command == "contact":
        _run_contacts(args)
    elif args.command == "research":
        _run_research(args)
    elif args.command == "commercial-intelligence":
        _run_commercial_intelligence(args)
    elif args.command == "decide":
        _run_automated_decision(args)
    elif args.command == "decide-reviewed":
        _run_reviewed_decision(args)
    elif args.command == "qualification-readiness":
        _run_qualification_readiness(args)
    elif args.command == "portfolio-readiness":
        _run_portfolio_readiness(args)
    elif args.command == "metric":
        _run_metric_command(args)
    elif args.command == "evaluate-ready":
        _run_evaluate_ready(args)
    elif args.command == "link-discovery-signals":
        _run_identity_matching(args)
    elif args.command == "identity-matches":
        print(json.dumps(_repository(args).list_identity_match_candidates(), indent=2, ensure_ascii=False))
    elif args.command == "corroborate-identity-matches":
        _run_identity_activity(args)
    elif args.command == "identity-activity-candidates":
        print(json.dumps(_repository(args).list_identity_activity_candidates(), indent=2, ensure_ascii=False))
    elif args.command == "token-discovery":
        if not 0 <= args.gecko_pages <= 10:
            parser.error("--gecko-pages must be between 0 and 10")
        if not 1 <= args.max_dex_market_candidates <= 50:
            parser.error("--max-dex-market-candidates must be between 1 and 50")
        if not 1 <= args.max_project_research_candidates <= 20:
            parser.error("--max-project-research-candidates must be between 1 and 20")
        if args.basket and not args.persist:
            parser.error("--basket requires --persist so the candidate basket survives workflow runs")

        queue_claim = None
        queue_discovery = None
        initial_persistence = None
        if args.basket:
            if pending_token_candidate_count(args.db) == 0:
                discovered_batch = PublicTokenDiscovery().discover(
                    search_queries=tuple(args.query),
                    gecko_pages=args.gecko_pages,
                    cmc_queries=tuple(args.cmc_query) if args.cmc_query else DEFAULT_CMC_QUERIES,
                    enable_cmc_api=args.enable_cmc_api,
                    enable_dextools_api=args.enable_dextools_api,
                )
                queue_discovery = enqueue_token_candidates(
                    args.db, discovered_batch.candidates, discovered_at=discovered_batch.observed_at,
                )
                initial_persistence = persist_token_candidates(
                    args.db, discovered_batch.candidates, observed_at=discovered_batch.observed_at,
                )
                queue_observed_at = discovered_batch.observed_at
                queue_source_status = discovered_batch.source_status
            else:
                queue_observed_at = datetime.now(timezone.utc).isoformat()
                queue_source_status = {
                    "persistent_candidate_basket": {
                        "status": "REUSED_PENDING",
                        "pending_before_claim": pending_token_candidate_count(args.db),
                    },
                }
            queue_claim = claim_token_candidate_batch(
                args.db, limit=args.max_project_research_candidates,
            )
            batch = SimpleNamespace(
                candidates=queue_claim["candidates"],
                observed_at=queue_observed_at,
                source_status=queue_source_status,
            )
        else:
            batch = PublicTokenDiscovery().discover(
                search_queries=tuple(args.query),
                gecko_pages=args.gecko_pages,
                cmc_queries=tuple(args.cmc_query) if args.cmc_query else DEFAULT_CMC_QUERIES,
                enable_cmc_api=args.enable_cmc_api,
                enable_dextools_api=args.enable_dextools_api,
            )
        dex_market_research = None
        dex_market_candidates_enriched = 0
        if not args.skip_dex_market_research:
            dex_market_research = PriorityChainDexResearch().research_candidate_market_data(
                batch.candidates, max_candidates=args.max_dex_market_candidates,
            )
            dex_market_candidates_enriched = _attach_dex_market_research_to_token_candidates(
                batch.candidates, dex_market_research,
            )

        cex_report = None
        cex_attached = 0
        if args.cex_orderbooks:
            symbols = [
                item.get("token_symbol") for item in batch.candidates
                if isinstance(item.get("token_symbol"), str)
            ]
            discovery = PublicTokenDiscovery()
            cex_report = discovery.cex_orderbook_research(
                symbols,
                max_symbols=20,
                slippage_trade_notional_quote=args.cex_slippage_trade_notional_quote,
            )
            cex_attached = discovery.attach_cex_orderbook_research(
                batch.candidates, cex_report, observed_at=batch.observed_at,
            )
        market_history_by_asset, market_history_lookup_status, market_history_collection = (
            _load_token_market_history(
                args, batch.candidates[:args.max_project_research_candidates],
            )
        )
        project_prospect_report = research_token_project_prospects(
            batch.candidates, max_candidates=args.max_project_research_candidates,
            market_history_by_asset=market_history_by_asset,
        )
        project_prospect_report["market_history_lookup_status"] = market_history_lookup_status
        persistence = initial_persistence
        if args.persist and batch.candidates:
            updated_persistence = persist_token_candidates(
                args.db, batch.candidates, observed_at=batch.observed_at,
            )
            persistence = {
                "discovery_batch": initial_persistence,
                "enrichment_batch": updated_persistence,
            } if initial_persistence is not None else updated_persistence
        report = {
            "observed_at": batch.observed_at,
            "candidate_count": len(batch.candidates),
            "source_status": batch.source_status,
            "cex_orderbook_research": cex_report,
            "dex_market_research": dex_market_research,
            "dex_market_candidates_enriched": dex_market_candidates_enriched,
            "cex_candidates_enriched": cex_attached,
            "token_project_prospect_research": project_prospect_report,
            "market_history_collection": market_history_collection,
            "candidates": batch.candidates,
            "persistence": persistence,
            "enrichment_queue": {
                "enabled": bool(args.basket),
                "claimed_count": queue_claim["claimed_count"] if queue_claim else 0,
                "pending_remaining": queue_claim["pending_remaining"] if queue_claim else None,
                "discovery_refill": queue_discovery,
                "status_before_completion": token_enrichment_queue_status(args.db) if args.basket else None,
            },
            "safety": {
                "read_only_sources": True,
                "paid_services_required": False,
                "legal_entity_identity_required": False,
                "token_to_company_attribution_required": False,
                "qualification_usable": False,
                "geckoterminal_enabled": args.gecko_pages > 0,
                "coinmarketcap_api_enabled": bool(args.enable_cmc_api),
                "dextools_api_enabled": bool(args.enable_dextools_api),
                "dex_market_research_enabled": dex_market_research is not None,
                "dex_market_research_max_candidates": args.max_dex_market_candidates,
                "commercial_need_verified": False,
                "companies_created": 0,
                "outreach_sent": False,
            },
        }
        rendered = json.dumps(report, indent=2, ensure_ascii=False, default=_token_discovery_json_default)
        if args.output:
            try:
                destination = write_json_output(args.output, rendered, overwrite=args.overwrite)
                if queue_claim and queue_claim["queue_ids"]:
                    complete_token_candidate_batch(
                        args.db, queue_claim["queue_ids"],
                        result_by_identity={
                            f"{item.get('chain_id', '').lower()}:{str(item.get('token_address', '')).lower() if str(item.get('token_address', '')).startswith('0x') else str(item.get('token_address', ''))}": item
                            for item in project_prospect_report.get("projects", [])
                            if item.get("chain_id") and item.get("token_address")
                        },
                    )
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
            print(json.dumps({
                "output": str(destination),
                "candidate_count": len(batch.candidates),
                "projects_researched": project_prospect_report.get("projects_researched", 0),
                "official_website_count": project_prospect_report.get("official_website_count", 0),
                "missing_official_website_count": project_prospect_report.get("missing_official_website_count", 0),
                "first_party_pages_fetched": project_prospect_report.get("first_party_pages_fetched", 0),
                "prospects_found": project_prospect_report.get("prospect_count", 0),
                "contact_channels_found": project_prospect_report.get("contact_channels_found", 0),
                "research_errors": len(project_prospect_report.get("errors", [])),
                "service_opportunity_counts": project_prospect_report.get("service_opportunity_counts", {}),
                "market_signal_counts": project_prospect_report.get("market_signal_counts", {}),
                "no_opportunity_reason_counts": project_prospect_report.get("no_opportunity_reason_counts", {}),
                "research_coverage_counts": project_prospect_report.get("research_coverage_counts", {}),
                "discovery_source_status": batch.source_status,
                "dex_market_research_summary": {
                    "candidate_count": dex_market_research.get("candidate_count", 0),
                    "supported_candidate_count": dex_market_research.get("supported_candidate_count", 0),
                    "researched_candidate_count": dex_market_research.get("researched_candidate_count", 0),
                    "source_failure_count": len(dex_market_research.get("source_failures", [])),
                    "candidates_with_project_links": sum(
                        bool(item.get("project_links"))
                        for item in dex_market_research.get("candidates", [])
                        if isinstance(item, dict)
                    ),
                } if isinstance(dex_market_research, dict) else None,
                "project_metadata_link_counts": {
                    "candidates_with_links": sum(
                        bool(item.get("links"))
                        for item in batch.candidates if isinstance(item, dict)
                    ),
                    "official_website_links": sum(
                        1 for item in batch.candidates if isinstance(item, dict)
                        for link in (item.get("links") if isinstance(item.get("links"), list) else [])
                        if isinstance(link, dict)
                        and str(link.get("type") or "").casefold()
                        in {"website", "official_website", "homepage", "web"}
                    ),
                    "public_social_links": sum(
                        1 for item in batch.candidates if isinstance(item, dict)
                        for link in (item.get("links") if isinstance(item.get("links"), list) else [])
                        if isinstance(link, dict)
                        and str(link.get("type") or "").casefold()
                        in {"telegram", "discord", "twitter", "x", "linkedin"}
                    ),
                },
                "market_history_lookup_status": market_history_lookup_status,
                "enrichment_queue": {
                    "enabled": bool(args.basket),
                    "claimed_count": queue_claim["claimed_count"] if queue_claim else 0,
                    "pending_remaining": queue_claim["pending_remaining"] if queue_claim else None,
                },
            }, sort_keys=True))
        else:
            print(rendered)
            if queue_claim and queue_claim["queue_ids"]:
                complete_token_candidate_batch(args.db, queue_claim["queue_ids"])
        if args.fail_on_source_error and (
            any(item.get("status") == "UNAVAILABLE" for item in batch.source_status.values())
            or bool(dex_market_research and dex_market_research.get("source_failures"))
        ):
            raise SystemExit(2)
    elif args.command == "token-candidates":
        if args.token_candidate_command == "set-state":
            try:
                actor = _authenticated_reviewer(args.actor)
                result = set_token_candidate_review_status(
                    args.db, args.candidate_id, args.target_state, actor=actor, notes=args.notes,
                )
                result["review_history"] = list_token_candidate_review_events(args.db, args.candidate_id)
            except (ValueError, KeyError) as exc:
                parser.error(str(exc))
        elif args.token_candidate_command == "link-company":
            try:
                actor = _authenticated_reviewer(args.actor)
                result = link_token_candidate_to_company(
                    args.db, args.candidate_id, args.company_id,
                    actor=actor, notes=args.notes,
                )
            except (ValueError, KeyError) as exc:
                parser.error(str(exc))
        elif args.token_candidate_command == "research":
            try:
                result = research_token_candidate(
                    args.db, args.candidate_id, persist=args.persist,
                )
            except (ValueError, KeyError) as exc:
                parser.error(str(exc))
        elif args.token_candidate_command == "observations":
            result = list_token_candidate_project_observations(args.db, limit=args.limit)
        else:
            result = list_token_candidates(args.db, limit=args.limit)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.command == "run-cycle":
        if args.autonomous:
            try:
                authenticate_automated_analyst()
            except Exception as exc:
                parser.error(str(exc))
        result = run_cycle(
            _repository(args), config_path=args.config, pipeline=args.pipeline,
            persist=(args.persist or args.autonomous), actor="research_automation",
            max_research_companies=args.max_research_companies,
            max_corroboration_articles=args.max_corroboration_articles,
            evaluate_reviewed=(args.evaluate_reviewed or args.autonomous),
            autonomous=args.autonomous,
        )
        if args.qualified_only:
            print(json.dumps(_repository(args).list_submissions(args.pipeline), indent=2, ensure_ascii=False))
        else:
            # Preserve the complete stage/error report in autonomous mode. The
            # qualified lead list is an additional report section, not a
            # replacement for discovery diagnostics and pipeline outcomes.
            if args.autonomous:
                submissions = _repository(args).list_submissions(args.pipeline)
                result["qualified_submissions"] = submissions
                result["qualified_submission_count"] = len(submissions)
            print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.fail_on_error and result.get("errors"):
            raise SystemExit(2)
    elif args.command == "lead-run":
        _run_lead_run(args)
    elif args.command == "new-company-domains":
        _repository(args)  # Ensure the core database schema exists before scanning.
        if args.action == "scan":
            result = scan_new_company_domains(
                args.db, pipeline=args.pipeline, persist=args.persist, actor="research_automation",
            )
        elif args.action == "web-search":
            result = discover_new_company_domains_from_web(
                args.db, pipeline=args.pipeline, persist=args.persist,
                max_queries=args.max_queries, max_results_per_query=args.search_results_per_query,
                actor="research_automation",
            )
        else:
            connection = sqlite3.connect(args.db)
            connection.row_factory = sqlite3.Row
            try:
                rows = connection.execute("""
                    SELECT candidate_id,signal_id,pipeline,source_url,candidate_domain,
                           matched_text,status,review_status,qualification_usable,created_at
                    FROM new_company_candidates ORDER BY candidate_id DESC
                """).fetchall()
                result = {"candidates": [dict(row) for row in rows], "count": len(rows)}
            except sqlite3.OperationalError:
                result = {"candidates": [], "count": 0}
            finally:
                connection.close()
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.command == "research-new-company-domain":
        _repository(args)
        result = research_new_company_domain(
            args.db, args.candidate_id, persist=args.persist, actor="research_automation",
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.command == "research-discovered-company-domains":
        _repository(args)
        if (args.research_domains or args.web_search) and not args.persist:
            parser.error("--research-domains/--web-search requires explicit --persist")
        if not 1 <= args.max_queries <= 12:
            parser.error("--max-queries must be between 1 and 12")
        if not 1 <= args.search_results_per_query <= 20:
            parser.error("--search-results-per-query must be between 1 and 20")
        web_search_report = None
        if args.web_search:
            web_search_report = discover_new_company_domains_from_web(
                args.db, pipeline=args.pipeline, persist=True,
                max_queries=args.max_queries, max_results_per_query=args.search_results_per_query,
            )
        domain_research = None
        if args.research_domains or args.web_search:
            domain_research = research_unreviewed_domain_candidates(
                args.db, limit=args.limit, pipeline=args.pipeline,
            )
        result = build_discovered_domain_prospect_report(
            args.db, limit=args.limit, pipeline=args.pipeline,
        )
        if web_search_report is not None:
            result["web_search"] = web_search_report
        if domain_research is not None:
            result["domain_research"] = domain_research
        rendered = json.dumps(result, indent=2, ensure_ascii=False)
        if args.output:
            write_json_output(args.output, rendered)
        if args.csv:
            write_company_prospects_csv(args.csv, result)
        print(json.dumps({
            "record_type": result["record_type"],
            "company_count": result["company_count"],
            "identity_candidates_loaded": result["identity_research"]["identity_candidates_loaded"],
            "company_records_created": result["identity_research"]["company_records_created"],
            "activity_based_service_fit_candidate_count": result.get("activity_based_service_fit_candidate_count", 0),
            "contact_channels_found": result["contact_research"]["channels_found"],
            "service_source_status_counts": result["service_research"]["source_status_counts"],
            "service_pages_attempted": result["service_research"]["pages_attempted"],
            "service_pages_fetched": result["service_research"]["pages_fetched"],
            "web_search_candidates_discovered": web_search_report["candidate_count"] if web_search_report else 0,
            "web_search_candidates_persisted": web_search_report["new_candidates_persisted"] if web_search_report else 0,
            "domain_candidates_researched": domain_research["researched_count"] if domain_research else 0,
            "domain_identity_candidates_found": domain_research["identity_candidates_found"] if domain_research else 0,
            "domain_candidate_fetch_failures": domain_research.get("fetch_failed_count", 0) if domain_research else 0,
            "json_output": args.output,
            "csv_output": args.csv,
            "qualification_effect": "NONE",
            "outreach_sent": False,
        }, indent=2))
    elif args.command == "research-company-services":
        _repository(args)
        result = build_registered_company_prospect_report(args.db, limit=args.limit)
        rendered = json.dumps(result, indent=2, ensure_ascii=False)
        if args.output:
            write_json_output(args.output, rendered)
        if args.csv:
            write_company_prospects_csv(args.csv, result)
        print(json.dumps({
            "record_type": result["record_type"],
            "company_count": result["company_count"],
            "activity_based_service_fit_candidate_count": result.get("activity_based_service_fit_candidate_count", 0),
            "service_provider_or_competitor_count": result.get("service_provider_or_competitor_count", 0),
            "contact_channels_found": result["contact_research"]["channels_found"],
            "service_source_status_counts": result["service_research"]["source_status_counts"],
            "service_pages_attempted": result["service_research"]["pages_attempted"],
            "service_pages_fetched": result["service_research"]["pages_fetched"],
            "json_output": args.output,
            "csv_output": args.csv,
            "qualification_effect": "NONE",
            "outreach_sent": False,
        }, indent=2))
    elif args.command == "db-backup":
        if args.encrypt:
            passphrase = os.environ.get("BD_MASTER_BACKUP_PASSPHRASE")
            if not passphrase:
                parser.error("--encrypt requires BD_MASTER_BACKUP_PASSPHRASE to be set")
            result = backup_database_encrypted(args.db, args.destination, passphrase)
        else:
            result = backup_database(args.db, args.destination)
        print(json.dumps(result, indent=2))
    elif args.command == "db-backup-download":
        result = download_verified_backup_from_s3(
            args.source, args.destination, overwrite=args.overwrite,
            minimum_retention_days=args.minimum_retention_days,
        )
        print(json.dumps(result, indent=2))
    elif args.command == "db-backup-upload":
        result = upload_encrypted_backup_to_s3(
            args.backup, args.destination, kms_key_id=args.kms_key_id,
            minimum_retention_days=args.minimum_retention_days,
        )
        print(json.dumps(result, indent=2))
    elif args.command == "db-backup-protection-check":
        result = verify_s3_backup_bucket_protection(
            args.bucket, minimum_retention_days=args.minimum_retention_days,
        )
        print(json.dumps(result, indent=2))
    elif args.command == "audit-outbox-deliver":
        result = deliver_audit_outbox_batch(
            _repository(args), args.destination,
            worker_id=args.worker_id,
            kms_key_id=args.kms_key_arn,
            application_account_id=args.application_account_id,
            expected_bucket_owner_account_id=args.audit_bucket_owner_account_id,
            minimum_retention_days=args.minimum_retention_days,
            limit=args.limit,
            lease_seconds=args.lease_seconds,
            max_attempts=args.max_attempts,
        )
        print(json.dumps(result, indent=2))
        if result["status"] != "PASS":
            raise SystemExit(2)
    elif args.command == "db-check":
        print(json.dumps(verify_database(args.db), indent=2))
    elif args.command == "db-backup-prune":
        result = plan_backup_retention(
            args.directory, prefix=args.prefix, suffix=args.suffix,
            retain_days=args.retain_days, keep_latest=args.keep_latest,
            apply=args.apply,
        )
        print(json.dumps(result, indent=2))
    elif args.command == "db-restore":
        passphrase = os.environ.get("BD_MASTER_BACKUP_PASSPHRASE")
        if not passphrase:
            parser.error("db-restore requires BD_MASTER_BACKUP_PASSPHRASE to be set")
        result = restore_database_encrypted(
            args.backup, args.destination, passphrase, overwrite=args.overwrite,
        )
        print(json.dumps(result, indent=2))
    elif args.command == "review-first-party-verification":
        _run_first_party_verification_review(args)
    elif args.command == "first-party-verifications":
        records = _repository(args).list_first_party_verifications(args.company_id, args.pipeline)
        print(json.dumps({
            "company_id": args.company_id,
            "count": len(records),
            "assessments": records,
            "qualification_usable": False,
        }, indent=2, ensure_ascii=False))
    elif args.command == "submissions":
        _run_submissions(args)
    elif args.command == "service-prospects":
        _run_service_prospects(args)


if __name__ == "__main__":
    main()
