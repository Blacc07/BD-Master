"""Company-level prospect views assembled only from verified token attribution."""
from __future__ import annotations


def build_company_prospect_report(
    candidates: list[dict], contact_reports: list[dict] | None = None
) -> dict:
    """Aggregate market-gap signals to a company only after verified attribution."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if contact_reports is None:
        contact_reports = []
    if not isinstance(contact_reports, list):
        raise ValueError("contact_reports must be a list")

    grouped: dict[tuple[str, str], dict] = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        attribution = candidate.get("company_attribution", {})
        if not isinstance(attribution, dict) or attribution.get(
            "attribution_status"
        ) != "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP":
            continue
        name = attribution.get("company_name")
        website = attribution.get("official_website")
        if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
            continue
        key = (name.casefold(), website.casefold())
        group = grouped.setdefault(key, {
            "company_name": name,
            "official_website": website,
            "attribution_evidence": [],
            "token_candidates": [],
            "business_weaknesses": [],
            "matched_service_opportunities": set(),
            "priority_score": 0.0,
            "priority_band": "LOW",
            "auto_qualified_token_count": 0,
            "contact_channels": [],
        })
        group["attribution_evidence"].append({
            "source_page_url": attribution.get("source_page_url"),
            "source_page_title": attribution.get("source_page_title"),
            "excerpt": attribution.get("excerpt"),
            "observed_at": attribution.get("observed_at"),
            "chain_id": attribution.get("chain_id"),
            "token_address": attribution.get("token_address"),
            "company_relationship_roles": attribution.get("company_relationship_roles", []),
        })
        decision = candidate.get("market_gap_assessment", {}).get(
            "automated_prospect_decision", {}
        )
        assessment = candidate.get("market_gap_assessment", {})
        signals = assessment.get("signals", [])
        token_decision = decision.get("status")
        if token_decision == "AUTO_QUALIFIED_PROSPECT":
            group["auto_qualified_token_count"] += 1
        score = decision.get("priority_score", 0)
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            group["priority_score"] = max(group["priority_score"], float(score))
        band = decision.get("priority_band")
        if band in {"HIGH", "MEDIUM", "LOW"}:
            if {"HIGH": 3, "MEDIUM": 2, "LOW": 1}[band] > {
                "HIGH": 3, "MEDIUM": 2, "LOW": 1
            }[group["priority_band"]]:
                group["priority_band"] = band
        for signal in signals if isinstance(signals, list) else []:
            if not isinstance(signal, dict):
                continue
            weakness = {
                "signal_code": signal.get("code"),
                "severity": signal.get("severity"),
                "observed_value": signal.get("observed_value"),
                "threshold": signal.get("threshold"),
                "interpretation": signal.get("interpretation"),
                "service_opportunity": signal.get("service_opportunity"),
            }
            if weakness not in group["business_weaknesses"]:
                group["business_weaknesses"].append(weakness)
            if isinstance(signal.get("service_opportunity"), str):
                group["matched_service_opportunities"].add(
                    signal["service_opportunity"]
                )
        group["token_candidates"].append({
            "token_symbol": candidate.get("token_symbol"),
            "chain_id": candidate.get("chain_id"),
            "token_address": candidate.get("token_address"),
            "market_gap_status": token_decision or "NOT_QUALIFIED",
            "priority_score": score,
        })

    for report in contact_reports:
        if not isinstance(report, dict):
            continue
        name = report.get("company_name")
        website = report.get("official_website")
        if not isinstance(name, str) or not isinstance(website, str):
            continue
        group = grouped.get((name.casefold(), website.casefold()))
        if group is None:
            continue
        for channel in report.get("candidates", []):
            if isinstance(channel, dict) and channel not in group["contact_channels"]:
                group["contact_channels"].append(channel)

    prospects = []
    for group in grouped.values():
        group["matched_service_opportunities"] = sorted(
            group["matched_service_opportunities"]
        )
        group["company_prospect_status"] = (
            "AUTO_QUALIFIED_COMPANY_PROSPECT"
            if group["auto_qualified_token_count"] else "ATTRIBUTED_COMPANY_RESEARCH_ONLY"
        )
        group["purchase_intent_confirmed"] = False
        group["decision_maker_required"] = False
        group["decision_maker_found"] = False
        group["contact_channel_count"] = len(group["contact_channels"])
        group["qualification_effect"] = "NONE"
        group["qualification_usable"] = False
        group["interpretation"] = (
            "Company attribution is supported by first-party evidence. Market-gap "
            "signals are inherited from the exactly attributed token candidates; "
            "they are prospecting indicators, not confirmed buyer intent."
        )
        prospects.append(group)
    prospects.sort(
        key=lambda item: (
            item["company_prospect_status"] == "AUTO_QUALIFIED_COMPANY_PROSPECT",
            item["priority_score"],
            item["company_name"].casefold(),
        ),
        reverse=True,
    )
    return {
        "record_type": "ATTRIBUTED_COMPANY_PROSPECT_REPORT",
        "company_count": len(prospects),
        "auto_qualified_company_prospect_count": sum(
            item["company_prospect_status"] == "AUTO_QUALIFIED_COMPANY_PROSPECT"
            for item in prospects
        ),
        "companies_without_decision_makers_retained": True,
        "companies": prospects,
        "qualification_effect": "NONE",
        "purchase_intent_confirmed": False,
        "outreach_sent": False,
    }
