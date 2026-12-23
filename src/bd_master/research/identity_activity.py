"""Converge exact identity and activity-language candidates without attribution claims."""
from __future__ import annotations

from bd_master.research.corroboration import assess_discovery_signal


def assess_identity_activity_candidate(record: dict) -> dict:
    if not isinstance(record, dict) or not isinstance(record.get("match"), dict):
        raise ValueError("Stored identity-match record is required")
    match = record["match"]
    if match.get("status") != "IDENTITY_MATCH_CANDIDATE":
        raise ValueError("Ambiguous identity candidates cannot be activity-converged")
    if match.get("review_status") != "UNREVIEWED" or match.get("qualification_usable") is not False:
        raise ValueError("Identity candidate must remain unreviewed and non-qualifying")
    signal = {
        "signal_id": match["signal_id"],
        "pipeline": match["pipeline"],
        "source_name": "RSS discovery",
        "publisher": None,
        "article_url": match["source_url"],
        "title": match["title"],
        "summary": match.get("summary", ""),
        "published_at": match.get("published_at"),
        "observed_at": match.get("observed_at"),
    }
    assessment = assess_discovery_signal(
        signal, official_website="https://" + match["company_domain"]
    )
    assessment.update({
        "identity_candidate_id": record["candidate_id"],
        "company_id": record["company_id"],
        "identity_match_method": match["match_method"],
        "identity_match_text": match["matched_text"],
        "record_type": "IDENTITY_AND_ACTIVITY_CONVERGENCE_CANDIDATE",
        "status": (
            "IDENTITY_AND_ACTIVITY_CANDIDATE"
            if assessment["status"] == "INDEPENDENT_SUPPORT_CANDIDATE"
            else assessment["status"]
        ),
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": assessment["warnings"] + [
            "Exact identity text and activity language in one article are still candidate signals, not verified entity attribution.",
            "No company-signal link, qualification evidence, score, hard gate, or submission is created.",
        ],
    })
    return assessment
