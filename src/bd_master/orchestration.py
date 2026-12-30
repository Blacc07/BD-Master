"""Coordinator for autonomous BD Master discovery, evidence promotion and qualification.

The autonomous path consumes only signed, approved pipeline-scoped evidence and
metrics derived from explicit verified claims. Raw discovery signals and unreviewed
research candidates are never used as qualification evidence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from urllib.parse import urlparse
from typing import Any

from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.discovery.web_search import discover_web_signals
from bd_master.sources.token_discovery import PublicTokenDiscovery
from bd_master.token_candidate_store import persist_token_candidates, list_token_candidates, link_token_candidate_to_company
from bd_master.token_candidate_research import research_token_candidate, list_token_candidate_project_observations
from bd_master.models import Pipeline
from bd_master.sources.commercial_runner import collect_commercial_research
from bd_master.research.identity_activity import assess_identity_activity_candidate
from bd_master.research.identity_matching import match_signal_to_companies
from bd_master.research.first_party import (
    inspect_first_party_page, fetch_discovered_research_pages,
)
from bd_master.research.people_discovery import extract_public_people_candidates
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.research.liquidity_need import detect_liquidity_need_candidate
from bd_master.research.hft_external_corroboration import (
    assess_hft_external_article, classify_external_corroboration_candidate,
)
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.qualification.first_party_verification import verify_first_party_page
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
from bd_master.qualification.decision import (
    CHECK_EVIDENCE_CLAIMS, PIPELINE_DIMENSIONS, evaluate_candidate,
)
from bd_master.qualification.automated_analyst import (
    authenticate_automated_analyst, sign_automated_decision,
)
from bd_master.qualification.automated_metrics import build_automated_commercial_metrics
from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
from bd_master.research.crypto_payment_external_corroboration import assess_external_payment_claims
from bd_master.research.corroboration_graph import build_corroboration_graph
from bd_master.new_company_discovery import (
    scan_database as scan_new_company_domains,
    extract_domain_candidates,
)
from bd_master.new_company_research import (
    research_candidate as research_new_company_domain,
    list_identity_candidates,
    automatically_register_identity_candidate,
)


@dataclass(frozen=True, slots=True)
class PipelineCycleResult:
    pipeline: str
    discovered: int
    newly_persisted: int
    identity_candidates: int
    activity_candidates: int
    errors: tuple[str, ...]


def _count_registered_companies(registrations: list[dict]) -> int:
    """Count only newly created company records from successful identity registration."""
    return sum(
        1 for item in registrations
        if isinstance(item, dict)
        and item.get("status") == "COMPANY_REGISTERED_FOR_RESEARCH"
    )




def _commercial_candidate_queue(
    pipeline: str,
    *,
    hft_assessments: list[dict] | None = None,
    payment_assessments: list[dict] | None = None,
    payment_metric_claims: list[dict] | None = None,
) -> dict:
    """Summarize stored research candidates awaiting review; never qualify them."""
    if pipeline == Pipeline.MARKET_MAKING_HFT.value:
        records = [item for item in (hft_assessments or []) if isinstance(item, dict)]
        direct = sum(
            bool((item.get("assessment") or {}).get("direct_market_making_language_found"))
            for item in records if isinstance(item.get("assessment"), dict)
        )
        return {
            "first_party_activity_assessments": len(records),
            "direct_activity_language_candidates": direct,
            "unreviewed_activity_assessments": sum(
                item.get("review_status") == "UNREVIEWED" for item in records
            ),
            "unreviewed_numeric_metric_claims": 0,
            "approved_numeric_metric_claims": 0,
            "rejected_numeric_metric_claims": 0,
        }
    if pipeline == Pipeline.CRYPTO_PAYMENTS.value:
        assessments = [
            item for item in (payment_assessments or []) if isinstance(item, dict)
        ]
        claims = [
            item for item in (payment_metric_claims or []) if isinstance(item, dict)
        ]
        return {
            "first_party_activity_assessments": len(assessments),
            "direct_activity_language_candidates": sum(
                bool((item.get("assessment") or {}).get("business_payment_language_found"))
                for item in assessments if isinstance(item.get("assessment"), dict)
            ),
            "unreviewed_activity_assessments": sum(
                item.get("review_status") == "UNREVIEWED" for item in assessments
            ),
            "unreviewed_numeric_metric_claims": sum(
                item.get("review_status") == "UNREVIEWED" and item.get("review_decision") is None
                for item in claims
            ),
            "approved_numeric_metric_claims": sum(
                item.get("review_decision") == "APPROVE_AS_METRIC" for item in claims
            ),
            "rejected_numeric_metric_claims": sum(
                item.get("review_decision") == "REJECT" for item in claims
            ),
        }
    raise ValueError(f"Unsupported commercial candidate pipeline: {pipeline}")



def _commercial_input_readiness(
    company: dict,
    pipeline: str,
    evidence: list[dict],
    available_metrics: dict,
) -> dict:
    """Report evidence/metric coverage without making a qualification decision."""
    required_claims = set(CHECK_EVIDENCE_CLAIMS[pipeline].values())
    present_claims = {
        item.get("claim") for item in evidence
        if isinstance(item, dict) and isinstance(item.get("claim"), str)
    }
    required_metrics = set(PIPELINE_DIMENSIONS[pipeline])
    present_metrics = set(available_metrics)
    missing_claims = sorted(required_claims - present_claims)
    missing_metrics = sorted(required_metrics - present_metrics)
    complete = not missing_claims and not missing_metrics
    return {
        "company_id": company["company_id"],
        "company_name": company["name"],
        "pipeline": pipeline,
        "status": "INPUTS_COMPLETE" if complete else "INPUTS_INCOMPLETE",
        "data_coverage_complete": complete,
        "required_claims": sorted(required_claims),
        "present_claims": sorted(required_claims & present_claims),
        "missing_required_claims": missing_claims,
        "required_metric_dimensions": sorted(required_metrics),
        "available_metric_dimensions": sorted(present_metrics & required_metrics),
        "missing_metric_dimensions": missing_metrics,
        "not_a_qualification_decision": True,
        "qualification_usable": False,
    }



def run_cycle(
    repository: Any,
    *,
    config_path: str | Path = "config/sources.toml",
    pipeline: str | None = None,
    persist: bool = False,
    actor: str = "pipeline_automation",
    max_research_companies: int = 10,
    max_corroboration_articles: int = 5,
    evaluate_reviewed: bool = False,
    autonomous: bool = False,
    commercial_adapters: tuple[Any, ...] = (),
) -> dict:
    """Run bounded discovery and candidate matching; persist only with explicit opt-in.

    Qualification is intentionally not synthesized from RSS text. Existing
    internally qualified submissions are reported, but new decisions are only
    created by the evidence-validated decision engine.
    """
    if not isinstance(commercial_adapters, (list, tuple)):
        raise ValueError("commercial_adapters must be a list or tuple")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    if not isinstance(evaluate_reviewed, bool):
        raise ValueError("evaluate_reviewed must be a boolean")
    if not isinstance(autonomous, bool):
        raise ValueError("autonomous must be a boolean")
    if autonomous:
        if not persist or not evaluate_reviewed:
            raise ValueError("Autonomous mode requires persistence and qualification")
        authenticate_automated_analyst()
    if isinstance(max_research_companies, bool) or not isinstance(max_research_companies, int) or not 1 <= max_research_companies <= 50:
        raise ValueError("max_research_companies must be an integer from 1 to 50")
    if isinstance(max_corroboration_articles, bool) or not isinstance(max_corroboration_articles, int) or not 1 <= max_corroboration_articles <= 20:
        raise ValueError("max_corroboration_articles must be an integer from 1 to 20")
    selected = [Pipeline(pipeline)] if pipeline else list(Pipeline)
    feeds = load_feeds(config_path)
    adapter = RSSDiscoveryAdapter(feeds)
    results: list[PipelineCycleResult] = []
    discovery_errors: list[str] = []
    discovered_records: list[dict] = []

    web_discovery_reports: list[dict] = []
    web_discovery_errors: list[str] = []
    for selected_pipeline in selected:
        errors: list[str] = []
        try:
            signals = list(adapter.discover(selected_pipeline))
        except Exception as exc:  # isolate source failures between the two pipelines
            signals = []
            errors.append(f"discovery: {type(exc).__name__}: {exc}")
        # Autonomous cycles include the free web-search adapter. Results enter
        # the same identity-matching/research pipeline as RSS, never qualification
        # directly; the signed analyst still consumes only admitted evidence.
        if autonomous:
            try:
                web_report = discover_web_signals(
                    pipeline=selected_pipeline,
                    max_results_per_query=8,
                    max_queries=6,
                )
                signals.extend(web_report.signals)
                web_discovery_reports.append({
                    "pipeline": selected_pipeline.value,
                    "query_count": web_report.query_count,
                    "signal_count": len(web_report.signals),
                    "source_status": web_report.source_status,
                })
                for source, source_result in web_report.source_status.items():
                    if source_result.get("status") == "UNAVAILABLE":
                        web_discovery_errors.append(
                            f"web_search {selected_pipeline.value} {source}: "
                            f"{source_result.get('error', 'Unavailable')}"
                        )
            except Exception as exc:
                web_discovery_errors.append(
                    f"web_search {selected_pipeline.value}: {type(exc).__name__}: {exc}"
                )
                web_discovery_reports.append({
                    "pipeline": selected_pipeline.value,
                    "query_count": 0,
                    "signal_count": 0,
                    "source_status": {"web_search": {
                        "status": "UNAVAILABLE", "error": type(exc).__name__,
                    }},
                })
        for signal in signals:
            if isinstance(signal, dict):
                discovered_records.append(signal)
            else:
                discovered_records.append({
                    "signal_id": signal.signal_id,
                    "pipeline": signal.pipeline.value,
                    "article_url": signal.article_url,
                    "title": signal.title,
                    "summary": signal.summary,
                    "published_at": signal.published_at,
                    "observed_at": signal.observed_at.isoformat(),
                })
        newly_persisted = 0
        if persist and signals:
            try:
                newly_persisted = repository.save_signals(signals, actor=actor)
            except Exception as exc:
                # A transient storage error for one pipeline must not discard
                # the other pipeline's independent discovery work/report.
                errors.append(f"persistence: {type(exc).__name__}: {exc}")
        results.append(PipelineCycleResult(
            pipeline=selected_pipeline.value,
            discovered=len(signals),
            newly_persisted=newly_persisted,
            identity_candidates=0,
            activity_candidates=0,
            errors=tuple(errors),
        ))
        discovery_errors.extend(errors)

    # Match unlinked RSS signals only against companies already in the database.
    # This is not new-company discovery and does not link or promote any signal.
    stored_signals = repository.list_unlinked_discovery_signals()
    selected_values = {item.value for item in selected}
    signals_by_id = {
        item["signal_id"]: item for item in stored_signals
        if item.get("pipeline") in selected_values
    }
    for item in discovered_records:
        if item.get("pipeline") in selected_values:
            signals_by_id.setdefault(item["signal_id"], item)
    signals_for_matching = list(signals_by_id.values())
    companies = repository.list_identity_match_companies()
    identity_matches: list[dict] = []
    matching_errors: list[str] = []
    for signal in signals_for_matching:
        try:
            identity_matches.extend(match_signal_to_companies(signal, companies))
        except Exception as exc:
            matching_errors.append(
                f"identity_matching {signal.get('signal_id', 'unknown')}: {type(exc).__name__}: {exc}"
            )

    identity_candidate_count = 0
    activity_candidate_count = 0
    identity_counts: dict[str, int] = {}
    activity_counts: dict[str, int] = {}
    for match in identity_matches:
        try:
            candidate_id = None
            if persist:
                candidate_id = repository.save_identity_match_candidate(match, actor=actor)
            identity_candidate_count += 1
            identity_counts[match["pipeline"]] = identity_counts.get(match["pipeline"], 0) + 1
            if match.get("status") != "IDENTITY_MATCH_CANDIDATE":
                continue
            assessment_input = (
                {"candidate_id": candidate_id, "match": match} if persist else match
            )
            assessment = assess_identity_activity_candidate(assessment_input)
            if assessment.get("status") == "IDENTITY_AND_ACTIVITY_CANDIDATE":
                if persist:
                    repository.save_identity_activity_candidate(
                        candidate_id, assessment, actor=actor,
                    )
                activity_candidate_count += 1
                activity_counts[match["pipeline"]] = activity_counts.get(match["pipeline"], 0) + 1
        except Exception as exc:
            matching_errors.append(
                f"candidate_processing {match.get('signal_id', 'unknown')}: {type(exc).__name__}: {exc}"
            )

    results = [
        PipelineCycleResult(
            pipeline=item.pipeline,
            discovered=item.discovered,
            newly_persisted=item.newly_persisted,
            identity_candidates=identity_counts.get(item.pipeline, 0),
            activity_candidates=activity_counts.get(item.pipeline, 0),
            errors=item.errors,
        )
        for item in results
    ]

    # Fetch one bounded homepage per matched, registered company. The resulting
    # language assessments remain candidate-only and never become qualification evidence.
    company_by_id = {item["company_id"]: item for item in companies}
    # Optional provider calls are research-only. Their observations never enter
    # reviewed evidence, metrics, qualification, or internal submissions.
    commercial_research = collect_commercial_research(
        commercial_adapters,
        list(company_by_id.values())[:max_research_companies],
        selected,
    )
    research_targets: dict[str, set[str]] = {}
    for match in identity_matches:
        if match.get("status") == "IDENTITY_MATCH_CANDIDATE":
            research_targets.setdefault(match["company_id"], set()).add(match["pipeline"])
    queued_research_companies = 0
    queued_research_company_ids: set[str] = set()
    if hasattr(repository, "list_companies_requiring_first_party_research"):
        try:
            for queued in repository.list_companies_requiring_first_party_research(selected_values):
                company_id = queued["company_id"]
                selected_pipeline = queued["pipeline"]
                if company_id in company_by_id and selected_pipeline in selected_values:
                    before = len(research_targets.get(company_id, set()))
                    research_targets.setdefault(company_id, set()).add(selected_pipeline)
                    if len(research_targets[company_id]) > before:
                        queued_research_companies += 1
                    queued_research_company_ids.add(company_id)
        except Exception as exc:
            matching_errors.append(
                f"first_party_research_queue: {type(exc).__name__}: {exc}"
            )
    research_errors: list[str] = []
    researched_companies = 0
    hft_assessments = 0
    payment_assessments = 0
    payment_metric_claims = 0
    payment_metric_claims_persisted = 0
    specialized_pages_fetched = 0
    public_decision_maker_candidates = 0
    public_decision_maker_candidates_persisted = 0
    public_decision_maker_contacts_promoted = 0
    public_decision_maker_candidates_rejected = 0
    liquidity_need_candidates = 0
    crypto_payment_buyer_signal_candidates = 0
    first_party_verifications: list[dict] = []
    first_party_verifications_persisted = 0
    first_party_evidence_promoted = 0
    for company_id, target_pipelines in list(research_targets.items())[:max_research_companies]:
        company = company_by_id.get(company_id)
        if not company:
            continue
        try:
            page = inspect_first_party_page(
                company["website"], company["website"], purpose="company",
            )
            observation = {
                "purpose": "company",
                "source_url": page["source_url"],
                "page_title": page["page_title"],
                "extracted_text": page["text"],
                "retrieved_at": page["retrieved_at"],
                "status": "UNREVIEWED",
                "qualification_effect": "NONE",
            }
            researched_companies += 1
            for target_pipeline in sorted(target_pipelines):
                verification = verify_first_party_page(
                    company, page, target_pipeline,
                )
                first_party_verifications.append(verification)
                if persist:
                    assessment_id = repository.save_first_party_verification(
                        company_id, verification, actor=actor,
                    )
                    if assessment_id:
                        first_party_verifications_persisted += 1
                        if hasattr(repository, "automatically_approve_first_party_verification"):
                            promotion = repository.automatically_approve_first_party_verification(
                                company_id, assessment_id,
                            )
                            if promotion.get("status") == "EVIDENCE_PROMOTED":
                                first_party_evidence_promoted += promotion.get("evidence_count", 0)
            if Pipeline.MARKET_MAKING_HFT.value in target_pipelines:
                assessment = assess_hft_first_party_observation(
                    observation, official_website=company["website"],
                )
                liquidity_candidate = detect_liquidity_need_candidate(
                    observation, official_website=company["website"],
                )
                assessment["liquidity_need_candidate"] = liquidity_candidate
                liquidity_need_candidates += liquidity_candidate["finding_count"]
                if persist:
                    repository.save_hft_activity_assessment(
                        company_id, assessment, actor=actor,
                    )
                hft_assessments += 1
            if Pipeline.CRYPTO_PAYMENTS.value in target_pipelines:
                assessment = assess_crypto_payment_first_party_observation(
                    observation, official_website=company["website"],
                )
                crypto_payment_buyer_signal_candidates += assessment.get("buyer_fit_signal_count", 0)
                if persist:
                    repository.save_crypto_payment_assessment(
                        company_id, assessment, actor=actor,
                    )
                payment_assessments += 1
                metric_claim_result = extract_crypto_payment_metric_claims(
                    observation, official_website=company["website"],
                )
                payment_metric_claims += metric_claim_result["claim_count"]
                if persist and metric_claim_result["claims"]:
                    saved_ids = repository.save_crypto_payment_metric_claims(
                        company_id, metric_claim_result, actor=actor,
                    )
                    payment_metric_claims_persisted += len(saved_ids)

            # Newly approved companies receive one bounded, pipeline-specific
            # multi-page pass. Product/market pages and decision-maker candidates
            # remain separate from qualification evidence.
            if company_id in queued_research_company_ids:
                categories = []
                if Pipeline.MARKET_MAKING_HFT.value in target_pipelines:
                    categories.append("market_activity")
                if Pipeline.CRYPTO_PAYMENTS.value in target_pipelines:
                    categories.append("payment_infrastructure")
                categories.append("decision_makers")
                try:
                    batch = fetch_discovered_research_pages(
                        company["website"], max_per_category=1,
                        include_categories=categories,
                        category_limits={"decision_makers": 3},
                    )
                    for purpose, page_records in batch.get("pages", {}).items():
                        for record in page_records:
                            if record.get("status") != "FETCHED_UNREVIEWED":
                                if record.get("error"):
                                    research_errors.append(
                                        f"specialized_research {company_id} {purpose}: {record['error']}"
                                    )
                                continue
                            try:
                                specialized_pages_fetched += 1
                                page = record.get("observation") or {}
                                page_observation = {
                                    "purpose": purpose,
                                    "source_url": page.get("source_url"),
                                    "page_title": page.get("page_title", ""),
                                    "extracted_text": page.get("text", ""),
                                    "retrieved_at": page.get("retrieved_at"),
                                    "structured_data": page.get("structured_data", []),
                                    "status": "UNREVIEWED",
                                    "qualification_effect": "NONE",
                                }
                                if (purpose == "market_activity"
                                        and Pipeline.MARKET_MAKING_HFT.value in target_pipelines):
                                    assessment = assess_hft_first_party_observation(
                                        page_observation, official_website=company["website"],
                                    )
                                    liquidity_candidate = detect_liquidity_need_candidate(
                                        page_observation, official_website=company["website"],
                                    )
                                    assessment["liquidity_need_candidate"] = liquidity_candidate
                                    liquidity_need_candidates += liquidity_candidate["finding_count"]
                                    if persist:
                                        repository.save_hft_activity_assessment(
                                            company_id, assessment, actor=actor,
                                        )
                                    hft_assessments += 1
                                elif (purpose == "payment_infrastructure"
                                        and Pipeline.CRYPTO_PAYMENTS.value in target_pipelines):
                                    assessment = assess_crypto_payment_first_party_observation(
                                        page_observation, official_website=company["website"],
                                    )
                                    crypto_payment_buyer_signal_candidates += assessment.get("buyer_fit_signal_count", 0)
                                    if persist:
                                        repository.save_crypto_payment_assessment(
                                            company_id, assessment, actor=actor,
                                        )
                                    payment_assessments += 1
                                    metric_claim_result = extract_crypto_payment_metric_claims(
                                        page_observation, official_website=company["website"],
                                    )
                                    payment_metric_claims += metric_claim_result["claim_count"]
                                    if persist and metric_claim_result["claims"]:
                                        saved_ids = repository.save_crypto_payment_metric_claims(
                                            company_id, metric_claim_result, actor=actor,
                                        )
                                        payment_metric_claims_persisted += len(saved_ids)
                                elif purpose == "decision_makers":
                                    people_result = extract_public_people_candidates(
                                        official_website=company["website"],
                                        company_name=company["name"],
                                        page=page,
                                    )
                                    public_decision_maker_candidates += people_result["candidate_count"]
                                    if persist and people_result["candidates"]:
                                        inserted = repository.save_public_contact_candidates(
                                            company_id, people_result, actor=actor,
                                        )
                                        public_decision_maker_candidates_persisted += inserted
                                        if autonomous:
                                            for candidate_record in repository.list_public_contact_candidates(company_id):
                                                if candidate_record.get("review_decision") is not None:
                                                    continue
                                                contact_decision = repository.automatically_approve_public_contact_candidate(
                                                    company_id, int(candidate_record["candidate_id"]),
                                                )
                                                if contact_decision.get("status") == "CONTACT_PROMOTED":
                                                    public_decision_maker_contacts_promoted += 1
                                                elif contact_decision.get("status") == "CANDIDATE_REJECTED":
                                                    public_decision_maker_candidates_rejected += 1
    
                            except Exception as exc:
                                research_errors.append(
                                    f"specialized_research {company_id} {purpose}: {type(exc).__name__}: {exc}"
                                )
                except Exception as exc:
                    research_errors.append(
                        f"specialized_research {company_id}: {type(exc).__name__}: {exc}"
                    )
        except Exception as exc:
            research_errors.append(
                f"first_party_research {company_id}: {type(exc).__name__}: {exc}"
            )

    # Independently inspect a small number of matched Crypto Payments articles.
    # A different publisher hostname is only a corroboration candidate, never proof
    # of editorial independence or a verified commercial metric.
    external_corroboration_candidates = 0
    external_corroboration_persisted = 0
    external_corroboration_triage: list[dict] = []
    external_corroboration_errors: list[str] = []
    external_article_graph_candidates: list[dict] = []
    article_targets: dict[str, list[str]] = {}
    for match in identity_matches:
        if (match.get("pipeline") == Pipeline.CRYPTO_PAYMENTS.value
                and match.get("status") == "IDENTITY_MATCH_CANDIDATE"):
            article_url = match.get("source_url")
            if isinstance(article_url, str):
                targets = article_targets.setdefault(match["company_id"], [])
                if article_url not in targets and len(targets) < max_corroboration_articles:
                    targets.append(article_url)
    for company_id, article_urls in article_targets.items():
        company = company_by_id.get(company_id)
        if not company:
            continue
        try:
            first_party_claims = repository.list_crypto_payment_metric_claims(company_id)
            prior_payment_candidates = (
                repository.list_crypto_payment_external_corroboration(company_id)
                if hasattr(repository, "list_crypto_payment_external_corroboration") else []
            )
        except Exception as exc:
            external_corroboration_errors.append(
                f"payment_corroboration {company_id}: first_party_claims "
                f"{type(exc).__name__}: {exc}"
            )
            continue
        for article_url in article_urls:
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
                    prior_external_candidates=prior_payment_candidates,
                )
                external_article_graph_candidates.append(candidate)
                external_corroboration_candidates += 1
                triage = classify_external_corroboration_candidate(candidate)
                triage.update({"company_id": company_id, "source_url": article_url})
                external_corroboration_triage.append(triage)
                if persist:
                    repository.save_crypto_payment_external_corroboration(
                        company_id, candidate, actor=actor,
                    )
                    external_corroboration_persisted += 1
                prior_payment_candidates.append({
                    "source_url": candidate["source_url"],
                    "publisher_domain": candidate["publisher_domain"],
                    "candidate": candidate,
                })
            except Exception as exc:
                external_corroboration_errors.append(
                    f"payment_corroboration {company_id} {article_url}: "
                    f"{type(exc).__name__}: {exc}"
                )

    # Independently inspect a bounded number of matched HFT articles. These
    # remain unreviewed corroboration candidates and never enter qualification.
    hft_external_corroboration_candidates = 0
    hft_external_corroboration_persisted = 0
    hft_external_corroboration_triage: list[dict] = []
    hft_external_corroboration_errors: list[str] = []
    hft_article_targets: dict[str, list[str]] = {}
    for match in identity_matches:
        if (match.get("pipeline") == Pipeline.MARKET_MAKING_HFT.value
                and match.get("status") == "IDENTITY_MATCH_CANDIDATE"):
            article_url = match.get("source_url")
            if isinstance(article_url, str):
                targets = hft_article_targets.setdefault(match["company_id"], [])
                if article_url not in targets and len(targets) < max_corroboration_articles:
                    targets.append(article_url)
    for company_id, article_urls in hft_article_targets.items():
        company = company_by_id.get(company_id)
        if not company:
            continue
        try:
            prior_hft_candidates = (
                repository.list_hft_external_corroboration(company_id)
                if hasattr(repository, "list_hft_external_corroboration") else []
            )
        except Exception as exc:
            hft_external_corroboration_errors.append(
                f"hft_corroboration {company_id}: prior_candidates {type(exc).__name__}: {exc}"
            )
            prior_hft_candidates = []
        prior_publisher_domains = [
            item.get("publisher_domain") for item in prior_hft_candidates
            if isinstance(item.get("publisher_domain"), str) and item.get("publisher_domain")
        ]
        prior_fingerprints = [
            item.get("candidate", {}).get("content_fingerprint")
            for item in prior_hft_candidates
            if isinstance(item.get("candidate"), dict)
            and item.get("candidate", {}).get("content_fingerprint")
        ]
        prior_content_shingles = [
            item.get("candidate", {}).get("content_shingles")
            for item in prior_hft_candidates
            if isinstance(item.get("candidate"), dict)
            and isinstance(item.get("candidate", {}).get("content_shingles"), list)
            and item.get("candidate", {}).get("content_shingles")
        ]
        for article_url in article_urls:
            try:
                page = inspect_first_party_page(
                    article_url, article_url, purpose="company",
                )
                observation = {
                    "source_url": page["source_url"],
                    "page_title": page["page_title"],
                    "extracted_text": page["text"],
                    "retrieved_at": page["retrieved_at"],
                    "published_at": page.get("published_at"),
                }
                candidate = assess_hft_external_article(
                    company, company["website"], observation,
                    prior_source_urls=prior_publisher_domains,
                    prior_content_fingerprints=prior_fingerprints,
                    prior_content_shingles=prior_content_shingles,
                )
                external_article_graph_candidates.append(candidate)
                hft_external_corroboration_candidates += 1
                triage = classify_external_corroboration_candidate(candidate)
                triage.update({"company_id": company_id, "source_url": article_url})
                hft_external_corroboration_triage.append(triage)
                if persist:
                    if not hasattr(repository, "save_hft_external_corroboration"):
                        raise RuntimeError("Repository does not support HFT external corroboration persistence")
                    repository.save_hft_external_corroboration(
                        company_id, candidate, actor=actor,
                    )
                    hft_external_corroboration_persisted += 1
                prior_publisher_domains.append(candidate["publisher_domain"])
                prior_fingerprints.append(candidate["content_fingerprint"])
                prior_content_shingles.append(candidate["content_shingles"])
            except Exception as exc:
                hft_external_corroboration_errors.append(
                    f"hft_corroboration {company_id} {article_url}: "
                    f"{type(exc).__name__}: {exc}"
                )

    external_corroboration_graph = build_corroboration_graph(external_article_graph_candidates)

    # Discover explicit unregistered-domain mentions from stored RSS articles.
    # In persist mode, fetch a small number of their homepages as unreviewed observations.
    # This stage never creates company records or promotes identity.
    new_company_scan: dict = {"candidate_count": 0, "newly_persisted": 0, "candidates": []}
    new_company_research_results: list[dict] = []
    new_company_identity_registrations: list[dict] = []
    new_company_errors: list[str] = []
    database_path = getattr(repository, "database_path", None)
    if database_path:
        try:
            new_company_scan = scan_new_company_domains(
                database_path,
                pipeline=pipeline,
                persist=persist,
                actor=actor,
            )
            if not persist:
                # Include current in-memory RSS results in dry-run reporting without DB writes.
                registered_domains = {
                    (urlparse(item.get("website", "")).hostname or "").lower().removeprefix("www.")
                    for item in companies
                }
                candidates = list(new_company_scan.get("candidates", []))
                seen_candidates = {
                    (item.get("signal_id"), item.get("candidate_domain")) for item in candidates
                }
                for signal in discovered_records:
                    if pipeline and signal.get("pipeline") != pipeline:
                        continue
                    article = urlparse(signal.get("article_url", ""))
                    if article.scheme != "https" or not article.hostname:
                        continue
                    excluded = set(registered_domains)
                    excluded.add(article.hostname)
                    text = " ".join((signal.get("title") or "", signal.get("summary") or ""))
                    for candidate in extract_domain_candidates(text, excluded_domains=excluded):
                        key = (signal.get("signal_id"), candidate["candidate_domain"])
                        if key in seen_candidates:
                            continue
                        seen_candidates.add(key)
                        candidates.append({
                            **candidate,
                            "signal_id": signal.get("signal_id"),
                            "pipeline": signal.get("pipeline"),
                            "source_url": signal.get("article_url"),
                        })
                new_company_scan["candidates"] = candidates
                new_company_scan["candidate_count"] = len(candidates)
            if persist:
                with sqlite3.connect(str(database_path)) as connection:
                    connection.row_factory = sqlite3.Row
                    for candidate in new_company_scan.get("candidates", [])[:max_research_companies]:
                        row = connection.execute(
                            """SELECT candidate_id FROM new_company_candidates
                               WHERE signal_id=? AND candidate_domain=?""",
                            (candidate["signal_id"], candidate["candidate_domain"]),
                        ).fetchone()
                        if row is None:
                            continue
                        result = research_new_company_domain(
                            str(database_path), int(row["candidate_id"]),
                            persist=True, actor=actor,
                        )
                        new_company_research_results.append(result)
                        if result.get("status") == "FETCH_FAILED":
                            new_company_errors.append(
                                f"new_company_homepage {candidate['candidate_domain']}: {result.get('error')}"
                            )
                        else:
                            for identity in list_identity_candidates(
                                str(database_path), int(row["candidate_id"]),
                            ):
                                try:
                                    registration = automatically_register_identity_candidate(
                                        str(database_path), int(identity["identity_candidate_id"]),
                                    )
                                    new_company_identity_registrations.append(registration)
                                    if registration.get("status") == "COMPANY_REGISTERED_FOR_RESEARCH":
                                        # Reuse the bounded homepage observation from the
                                        # identity check so new domains can enter the same
                                        # autonomous qualification cycle without a human gate.
                                        page_observation = {
                                            "source_url": result.get("source_url"),
                                            "page_title": result.get("page_title"),
                                            "text": result.get("text_excerpt", ""),
                                            "retrieved_at": result.get("retrieved_at"),
                                        }
                                        company_observation = {
                                            "company_id": registration["company_id"],
                                            "name": registration["company_name"],
                                            "website": registration["official_website"],
                                        }
                                        verification = verify_first_party_page(
                                            company_observation, page_observation,
                                            result.get("pipeline"),
                                        )
                                        if verification.get("status") == "SOURCE_AND_IDENTITY_VERIFIED":
                                            assessment_id = repository.save_first_party_verification(
                                                registration["company_id"], verification, actor=actor,
                                            )
                                            if assessment_id:
                                                first_party_verifications_persisted += 1
                                                promotion = repository.automatically_approve_first_party_verification(
                                                    registration["company_id"], assessment_id,
                                                )
                                                if promotion.get("status") == "EVIDENCE_PROMOTED":
                                                    first_party_evidence_promoted += promotion.get("evidence_count", 0)
                                except Exception as exc:
                                    new_company_errors.append(
                                        f"new_company_identity {candidate['candidate_domain']} "
                                        f"{identity.get('identity_candidate_id')}: {type(exc).__name__}: {exc}"
                                    )
        except Exception as exc:
            new_company_errors.append(
                f"new_company_domain_discovery: {type(exc).__name__}: {exc}"
            )

    # Authenticated autonomous token-project bridge. Token observations remain
    # research-only; exact official-domain matches may link to registered companies.
    token_project_reports: list[dict] = []
    token_project_errors: list[str] = []
    token_discovery_report: dict = {"status": "SKIPPED_NOT_AUTONOMOUS", "source_status": {}}
    if autonomous and hasattr(repository, "database_path"):
        try:
            database_path = repository.database_path
            token_batch = PublicTokenDiscovery().discover(
                search_queries=("market making", "stablecoin", "exchange", "payment", "liquidity"),
                gecko_pages=1,
            )
            token_persist = persist_token_candidates(
                database_path, token_batch.candidates,
                observed_at=datetime.now(timezone.utc).isoformat(),
            )
            token_discovery_report = {
                "status": "COMPLETED" if token_batch.candidates else "COMPLETED_NO_CANDIDATES",
                "candidate_count": len(token_batch.candidates),
                "persisted": token_persist,
                "source_status": token_batch.source_status,
            }
            companies_for_token_match = repository.list_companies()
            existing_observations = {
                item["token_candidate_id"]: item
                for item in list_token_candidate_project_observations(database_path, limit=1000)
            }
            token_rows = list_token_candidates(database_path, limit=100)
            for token in token_rows.get("candidates", []):
                candidate_id = token["token_candidate_id"]
                if not token.get("project_url"):
                    continue
                prior = existing_observations.get(candidate_id)
                if prior:
                    try:
                        observed = datetime.fromisoformat(prior["retrieved_at"].replace("Z", "+00:00"))
                        if (datetime.now(timezone.utc) - observed).total_seconds() < 7 * 86400:
                            continue
                    except (TypeError, ValueError):
                        pass
                try:
                    observation = research_token_candidate(
                        database_path, candidate_id, persist=True,
                        actor="bd-master-automated-analyst", autonomous=True,
                    )
                    project_host = (urlparse(observation["official_website"]).hostname or "").lower().removeprefix("www.").rstrip(".")
                    matches = [
                        company for company in companies_for_token_match
                        if (urlparse(company.get("website") or "").hostname or "").lower().removeprefix("www.").rstrip(".") == project_host
                    ]
                    link = None
                    if len(matches) == 1:
                        link = link_token_candidate_to_company(
                            database_path, candidate_id, matches[0]["company_id"],
                            actor="bd-master-automated-analyst",
                            notes="Authenticated automated attribution: exact HTTPS official-domain match; no qualification effect.",
                            automated=True,
                        )
                    token_project_reports.append({
                        "token_candidate_id": candidate_id,
                        "status": "RESEARCHED",
                        "identity_candidate_count": len(observation.get("identity_candidates", [])),
                        "service_interest_pipelines": sorted(observation.get("service_interest_signals", {}).keys()),
                        "company_match_count": len(matches),
                        "company_link": link,
                        "qualification_effect": "NONE",
                    })
                except Exception as exc:
                    token_project_errors.append(
                        f"token_candidate {candidate_id}: {type(exc).__name__}: {exc}"
                    )
        except Exception as exc:
            token_project_errors.append(
                f"token_project_bridge: {type(exc).__name__}: {exc}"
            )

    # Qualification consumes only admitted evidence and accepted commercial metrics.
    # Token observations and attribution links are not evidence.
    qualification_results: list[dict] = []
    qualification_errors: list[dict] = []
    commercial_input_readiness: list[dict] = []
    if evaluate_reviewed:
        for company in repository.list_companies():
            for selected_pipeline in [item.value for item in selected]:
                try:
                    metrics = repository.list_reviewed_commercial_metrics(
                        company["company_id"], selected_pipeline,
                    )
                    evidence_rows = repository.list_pipeline_evidence(
                        company["company_id"], selected_pipeline,
                    )
                    base_payload = build_reviewed_evidence_payload(
                        repository, company["company_id"], selected_pipeline, metrics,
                    )
                    automated_metrics = build_automated_commercial_metrics(
                        selected_pipeline, base_payload.get("evidence", []),
                    )
                    combined_metrics = {**automated_metrics, **metrics}
                    payload = (
                        build_reviewed_evidence_payload(
                            repository, company["company_id"], selected_pipeline, combined_metrics,
                        )
                        if combined_metrics != metrics else base_payload
                    )
                    candidate_queue = _commercial_candidate_queue(
                        selected_pipeline,
                        hft_assessments=(
                            repository.list_hft_activity_assessments(company["company_id"])
                            if selected_pipeline == Pipeline.MARKET_MAKING_HFT.value
                            and hasattr(repository, "list_hft_activity_assessments") else []
                        ),
                        payment_assessments=(
                            repository.list_crypto_payment_assessments(company["company_id"])
                            if selected_pipeline == Pipeline.CRYPTO_PAYMENTS.value
                            and hasattr(repository, "list_crypto_payment_assessments") else []
                        ),
                        payment_metric_claims=(
                            repository.list_crypto_payment_metric_claims(company["company_id"])
                            if selected_pipeline == Pipeline.CRYPTO_PAYMENTS.value
                            and hasattr(repository, "list_crypto_payment_metric_claims") else []
                        ),
                    )
                    commercial_input_readiness.append({
                        **_commercial_input_readiness(
                            company, selected_pipeline, payload.get("evidence", []),
                            payload.get("commercial_metrics", {}),
                        ),
                        "research_candidate_queue": candidate_queue,
                        "candidate_queue_qualification_usable": False,
                    })
                    if not evidence_rows and not metrics:
                        continue
                    decision = evaluate_candidate(payload).to_dict()
                    if persist:
                        # Persisted qualification decisions must be signed by the
                        # authenticated automated service principal. Caller labels
                        # are not accepted as analyst identity.
                        decision = sign_automated_decision(decision)
                        decision_actor = decision["analyst_attribution"]["principal"]
                    else:
                        decision_actor = actor
                    decision_id = (
                        repository.save_automated_decision(
                            company["company_id"], decision, actor=decision_actor,
                        ) if persist else None
                    )
                    qualification_results.append({
                        "company_id": company["company_id"],
                        "company_name": company["name"],
                        "pipeline": selected_pipeline,
                        "decision_id": decision_id,
                        "status": decision["status"],
                        "reasons": list(decision["reasons"]),
                        "submission_eligible": decision["submission_eligible"],
                        "opportunity_score": decision["opportunity_score"],
                        "evidence_confidence": decision["evidence_confidence"],
                        "analyst_attribution": decision.get("analyst_attribution"),
                        "reviewed_evidence_count": len(payload["evidence"]),
                        "fresh_metric_names": sorted(payload["commercial_metrics"]),
                        "automated_metric_names": sorted(set(automated_metrics) - set(metrics)),
                        "missing_hard_checks": [
                            name for name, status in payload["hard_checks"].items()
                            if status != "PASS"
                        ],
                        "stale_evidence_excluded": payload["stale_evidence"],
                        "stale_metrics_excluded": payload["stale_metrics"],
                    })
                except Exception as exc:
                    qualification_errors.append({
                        "company_id": company["company_id"],
                        "pipeline": selected_pipeline,
                        "error": f"{type(exc).__name__}: {exc}",
                    })

    submissions = repository.list_submissions(pipeline)
    newly_registered_companies = _count_registered_companies(new_company_identity_registrations)
    return {
        "new_company_identity_registrations": new_company_identity_registrations,
        "run_mode": "PERSIST" if persist else "DRY_RUN",
        "actor": actor,
        "pipelines": [asdict(item) for item in results],
        "first_party_verifications": first_party_verifications,
        "external_corroboration_triage": external_corroboration_triage + hft_external_corroboration_triage,
        "external_corroboration_graph": external_corroboration_graph,
        "web_search_discovery": web_discovery_reports,
        "token_discovery": token_discovery_report,
        "token_project_research": token_project_reports,
        "reviewed_qualification_results": qualification_results,
        "reviewed_qualification_errors": qualification_errors,
        "commercial_input_readiness": commercial_input_readiness,
        "commercial_research": commercial_research,
        "totals": {
            "discovered": sum(item.discovered for item in results),
            "web_search_signals": sum(item["signal_count"] for item in web_discovery_reports),
            "web_search_queries": sum(item["query_count"] for item in web_discovery_reports),
            "token_candidates_discovered": token_discovery_report.get("candidate_count", 0),
            "token_projects_researched": len(token_project_reports),
            "token_company_links_created": sum(item.get("company_link", {}).get("status") == "LINKED" for item in token_project_reports if isinstance(item.get("company_link"), dict)),
            "newly_persisted": sum(item.newly_persisted for item in results),
            "identity_match_candidates": identity_candidate_count,
            "identity_and_activity_candidates": activity_candidate_count,
            "companies_researched": researched_companies,
            "companies_queued_for_first_party_research": queued_research_companies,
            "specialized_first_party_pages_fetched": specialized_pages_fetched,
            "public_decision_maker_candidates": public_decision_maker_candidates,
            "liquidity_need_signal_candidates": liquidity_need_candidates,
            "crypto_payment_buyer_signal_candidates": crypto_payment_buyer_signal_candidates,
            "public_decision_maker_candidates_persisted": public_decision_maker_candidates_persisted,
            "public_decision_maker_contacts_promoted": public_decision_maker_contacts_promoted,
            "public_decision_maker_candidates_rejected": public_decision_maker_candidates_rejected,
            "hft_assessments": hft_assessments,
            "crypto_payment_assessments": payment_assessments,
            "crypto_payment_metric_claims": payment_metric_claims,
            "crypto_payment_metric_claims_persisted": payment_metric_claims_persisted,
            "first_party_source_verifications": len(first_party_verifications),
            "first_party_source_verifications_persisted": first_party_verifications_persisted,
            "first_party_claims_attributed": sum(
                len(item.get("verified_claims", [])) for item in first_party_verifications
            ),
            "crypto_payment_external_corroboration_candidates": external_corroboration_candidates,
            "crypto_payment_external_corroboration_persisted": external_corroboration_persisted,
            "hft_external_corroboration_candidates": hft_external_corroboration_candidates,
            "hft_external_corroboration_persisted": hft_external_corroboration_persisted,
            "external_corroboration_auto_rejected": sum(item["decision"] == "AUTO_REJECT" for item in external_corroboration_triage + hft_external_corroboration_triage),
            "external_corroboration_quarantined": sum(item["decision"] == "QUARANTINE" for item in external_corroboration_triage + hft_external_corroboration_triage),
            "external_corroboration_graph_nodes": external_corroboration_graph["node_count"],
            "external_corroboration_graph_edges": external_corroboration_graph["edge_count"],
            "new_company_domain_candidates": new_company_scan.get("candidate_count", 0),
            "new_company_domain_candidates_persisted": new_company_scan.get("newly_persisted", 0),
            "new_company_homepages_researched": sum(
                item.get("status") == "FETCHED_UNREVIEWED" for item in new_company_research_results
            ),
            "new_company_homepage_refreshes_skipped": sum(
                item.get("status") == "SKIPPED_RECENTLY_RESEARCHED" for item in new_company_research_results
            ),
            "new_company_identity_candidates": sum(
                len(item.get("identity_candidates", [])) for item in new_company_research_results
            ),
            "new_company_identity_candidates_persisted": sum(
                item.get("identity_candidates_persisted", 0) for item in new_company_research_results
            ),
            "new_company_homepage_fetch_failures": sum(
                item.get("status") == "FETCH_FAILED" for item in new_company_research_results
            ),
            "new_company_identity_registrations": len(new_company_identity_registrations),
            "new_company_records_created": newly_registered_companies,
            "new_company_signals_linked": newly_registered_companies,
            "current_internal_submissions": len(submissions),
            "reviewed_companies_evaluated": len(qualification_results),
            "reviewed_qualification_errors": len(qualification_errors),
            "commercial_input_readiness_records": len(commercial_input_readiness),
            "commercial_input_complete": sum(
                item["data_coverage_complete"] for item in commercial_input_readiness
            ),
            "commercial_input_incomplete": sum(
                not item["data_coverage_complete"] for item in commercial_input_readiness
            ),
            "commercial_research_observations": commercial_research["observation_count"],
            "commercial_research_provider_calls": commercial_research["attempted_provider_calls"],
        },
        "stages": {
            "rss_discovery": "COMPLETED_WITH_ERRORS" if discovery_errors else "COMPLETED",
            "web_search_discovery": (
                "COMPLETED_WITH_ERRORS" if web_discovery_errors else
                "COMPLETED" if web_discovery_reports else "SKIPPED_NOT_AUTONOMOUS"
            ),
            "registered_company_identity_matching": (
                "COMPLETED_WITH_ERRORS" if matching_errors else "COMPLETED"
            ),
            "activity_language_convergence": "COMPLETED",
            "first_party_research": (
                "COMPLETED_WITH_ERRORS" if research_errors else
                "COMPLETED_FOR_MATCHED_AND_REVIEW_REQUIRED_COMPANIES" if researched_companies else
                "SKIPPED_NO_RESEARCH_TARGETS"
            ),
            "hft_external_article_corroboration": (
                "COMPLETED_WITH_ERRORS" if hft_external_corroboration_errors else
                "COMPLETED" if hft_external_corroboration_candidates else
                "SKIPPED_NO_UNAMBIGUOUS_HFT_ARTICLE_MATCHES"
            ),
            "crypto_payment_external_article_corroboration": (
                "COMPLETED_WITH_ERRORS" if external_corroboration_errors else
                "COMPLETED" if external_corroboration_candidates else
                "SKIPPED_NO_UNAMBIGUOUS_PAYMENT_ARTICLE_MATCHES"
            ),
            "new_company_domain_discovery": (
                "COMPLETED_WITH_ERRORS" if new_company_errors else
                "COMPLETED" if database_path else "SKIPPED_REPOSITORY_HAS_NO_DATABASE_PATH"
            ),
            "new_company_homepage_research": (
                "COMPLETED_WITH_ERRORS" if new_company_errors else
                "COMPLETED_WITH_REFRESH_COOLDOWN_SKIPS" if any(
                    item.get("status") == "SKIPPED_RECENTLY_RESEARCHED"
                    for item in new_company_research_results
                ) else
                "COMPLETED_UNREVIEWED_OBSERVATIONS" if new_company_research_results else
                "CANDIDATES_ONLY_OR_DRY_RUN"
            ),
            "company_specific_commercial_research": commercial_research["status"],
            "qualification": (
                "COMPLETED_WITH_ERRORS" if qualification_errors else
                "COMPLETED_REVIEWED_EVIDENCE_ONLY" if evaluate_reviewed else
                "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"
            ),
            "internal_submission": (
                "DECISIONS_PERSISTED_FROM_REVIEWED_EVIDENCE" if evaluate_reviewed and persist else
                "DECISION_PREVIEW_ONLY" if evaluate_reviewed else
                "EXISTING_SUBMISSIONS_REPORTED_ONLY"
            ),
        },
        "safety": {
            "new_company_records_created": newly_registered_companies,
            "signals_linked_or_promoted": newly_registered_companies,
            "candidate_records_are_qualification_evidence": False,
            "external_corroboration_candidates_are_qualification_evidence": False,
            "first_party_verification_assessments_are_qualification_evidence": False,
            "qualification_inputs_reviewed_only": True,
            "commercial_research_observations_qualification_usable": False,
            "commercial_research_persisted": False,
            "automated_first_party_evidence_promotion": True,
            "automated_public_contact_policy": bool(autonomous),
            "public_contact_discovery_affects_qualification": False,
            "unreviewed_candidates_used_for_qualification": False,
            "qualification_decisions_persisted": bool(evaluate_reviewed and persist),
            "automated_outreach": False,
            "trading_or_payments": False,
        },
        "errors": discovery_errors + web_discovery_errors + token_project_errors + matching_errors + research_errors + external_corroboration_errors + hft_external_corroboration_errors + new_company_errors + qualification_errors,
    }
