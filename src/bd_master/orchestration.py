"""Conservative coordinator for the currently implemented BD Master stages.

This runner deliberately stops before qualification when candidate research has not
produced verified, source-backed decision inputs. Candidate discovery signals and
language matches are never promoted into qualification evidence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.models import Pipeline
from bd_master.research.identity_activity import assess_identity_activity_candidate
from bd_master.research.identity_matching import match_signal_to_companies


@dataclass(frozen=True, slots=True)
class PipelineCycleResult:
    pipeline: str
    discovered: int
    newly_persisted: int
    identity_candidates: int
    activity_candidates: int
    errors: tuple[str, ...]


def run_cycle(
    repository: Any,
    *,
    config_path: str | Path = "config/sources.toml",
    pipeline: str | None = None,
    persist: bool = False,
    actor: str = "pipeline_automation",
) -> dict:
    """Run bounded discovery and candidate matching; persist only with explicit opt-in.

    Qualification is intentionally not synthesized from RSS text. Existing
    internally qualified submissions are reported, but new decisions are only
    created by the evidence-validated decision engine.
    """
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    selected = [Pipeline(pipeline)] if pipeline else list(Pipeline)
    feeds = load_feeds(config_path)
    adapter = RSSDiscoveryAdapter(feeds)
    results: list[PipelineCycleResult] = []
    discovery_errors: list[str] = []

    for selected_pipeline in selected:
        errors: list[str] = []
        try:
            signals = adapter.discover(selected_pipeline)
        except Exception as exc:  # isolate source failures between the two pipelines
            signals = []
            errors.append(f"discovery: {type(exc).__name__}: {exc}")
        newly_persisted = (
            repository.save_signals(signals, actor=actor) if persist and signals else 0
        )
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
    signals = repository.list_unlinked_discovery_signals()
    companies = repository.list_identity_match_companies()
    identity_matches: list[dict] = []
    for signal in signals:
        identity_matches.extend(match_signal_to_companies(signal, companies))

    identity_candidate_count = 0
    activity_candidate_count = 0
    for match in identity_matches:
        if persist:
            candidate_id = repository.save_identity_match_candidate(match, actor=actor)
            identity_candidate_count += 1
            if match.get("status") != "IDENTITY_MATCH_CANDIDATE":
                continue
            assessment = assess_identity_activity_candidate({
                "candidate_id": candidate_id,
                "match": match,
            })
            if assessment.get("status") == "IDENTITY_AND_ACTIVITY_CANDIDATE":
                repository.save_identity_activity_candidate(
                    candidate_id, assessment, actor=actor,
                )
                activity_candidate_count += 1
        else:
            identity_candidate_count += 1
            if match.get("status") != "IDENTITY_MATCH_CANDIDATE":
                continue
            assessment = assess_identity_activity_candidate(match)
            if assessment.get("status") == "IDENTITY_AND_ACTIVITY_CANDIDATE":
                activity_candidate_count += 1

    # Report existing submissions; this runner does not invent decision inputs.
    submissions = repository.list_submissions(pipeline)
    return {
        "run_mode": "PERSIST" if persist else "DRY_RUN",
        "actor": actor,
        "pipelines": [asdict(item) for item in results],
        "totals": {
            "discovered": sum(item.discovered for item in results),
            "newly_persisted": sum(item.newly_persisted for item in results),
            "identity_match_candidates": identity_candidate_count,
            "identity_and_activity_candidates": activity_candidate_count,
            "current_internal_submissions": len(submissions),
        },
        "stages": {
            "rss_discovery": "COMPLETED_WITH_SOURCE_ERRORS" if discovery_errors else "COMPLETED",
            "registered_company_identity_matching": "COMPLETED",
            "activity_language_convergence": "COMPLETED",
            "first_party_research": "NOT_RUN_NO_AUTOMATIC_NEW_COMPANY_ONBOARDING",
            "qualification": "NOT_RUN_REQUIRES_VERIFIED_SOURCE_BACKED_DECISION_INPUTS",
            "internal_submission": "EXISTING_SUBMISSIONS_REPORTED_ONLY",
        },
        "safety": {
            "new_company_records_created": 0,
            "signals_linked_or_promoted": 0,
            "candidate_records_are_qualification_evidence": False,
            "automated_outreach": False,
            "trading_or_payments": False,
        },
        "errors": discovery_errors,
    }
