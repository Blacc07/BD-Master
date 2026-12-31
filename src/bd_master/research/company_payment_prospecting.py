"""Bounded first-party payment-platform activity research for attributed companies.

The report identifies payment/checkout activity and whether crypto-payment
support was observed in the limited pages inspected. It does not infer buyer
intent or claim a capability gap from absence alone.
"""
from __future__ import annotations

from bd_master.research.first_party import fetch_discovered_research_pages
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation


def research_company_payment_opportunities(
    companies: list[dict], *, max_companies: int = 50, max_pages_per_company: int = 3,
) -> dict:
    if not isinstance(companies, list):
        raise ValueError("companies must be a list")
    if isinstance(max_companies, bool) or not isinstance(max_companies, int) or not 1 <= max_companies <= 100:
        raise ValueError("max_companies must be between 1 and 100")
    if isinstance(max_pages_per_company, bool) or not isinstance(max_pages_per_company, int) or not 1 <= max_pages_per_company <= 3:
        raise ValueError("max_pages_per_company must be between 1 and 3")

    results = []
    seen = set()
    for company in companies:
        if not isinstance(company, dict):
            continue
        name, website = company.get("company_name"), company.get("official_website")
        if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
            continue
        key = (name.casefold(), website.casefold())
        if key in seen:
            continue
        seen.add(key)
        if len(results) >= max_companies:
            break
        company_result = {
            "company_name": name,
            "official_website": website,
            "pages_attempted": 0,
            "pages_assessed": 0,
            "payment_platform_activity_findings": [],
            "crypto_payment_support_findings": [],
            "integration_fit_review_candidates": [],
            "source_status": "UNAVAILABLE",
        }
        try:
            batch = fetch_discovered_research_pages(
                website,
                max_per_category=max_pages_per_company,
                include_categories=["payment_infrastructure"],
            )
            company_result["pages_attempted"] = batch["candidate_pages_attempted"]
            company_result["source_status"] = "OK"
            for record in batch["pages"].get("payment_infrastructure", []):
                observation = record.get("observation")
                if not isinstance(observation, dict):
                    continue
                assessment_input = {
                    "purpose": observation.get("purpose"),
                    "source_url": observation.get("source_url"),
                    "page_title": observation.get("page_title"),
                    "extracted_text": observation.get("text", ""),
                    "retrieved_at": observation.get("retrieved_at"),
                    "status": "UNREVIEWED",
                    "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
                }
                assessment = assess_crypto_payment_first_party_observation(
                    assessment_input, official_website=website,
                )
                company_result["pages_assessed"] += 1
                finding = {
                    "source_url": assessment["source_url"],
                    "page_title": assessment["page_title"],
                    "retrieved_at": assessment["retrieved_at"],
                    "assessment": assessment["assessment"],
                    "payment_platform_activity_found": assessment["payment_platform_activity_found"],
                    "crypto_payment_support_found": assessment["crypto_payment_support_found"],
                    "findings": assessment["findings"],
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                }
                if assessment["payment_platform_activity_found"]:
                    company_result["payment_platform_activity_findings"].append(finding)
                if assessment["crypto_payment_support_found"]:
                    company_result["crypto_payment_support_findings"].append(finding)
                if assessment["potential_crypto_payment_integration_fit"]:
                    company_result["integration_fit_review_candidates"].append(finding)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            company_result["source_status"] = "UNAVAILABLE"
            company_result["error_type"] = type(exc).__name__

        company_result["payment_platform_activity_candidate"] = bool(
            company_result["payment_platform_activity_findings"]
        )
        company_result["crypto_payment_support_observed"] = bool(
            company_result["crypto_payment_support_findings"]
        )
        company_result["crypto_payment_integration_fit_candidate"] = bool(
            company_result["integration_fit_review_candidates"]
            and not company_result["crypto_payment_support_findings"]
        )
        company_result["qualification_effect"] = "NONE"
        company_result["qualification_usable"] = False
        results.append(company_result)

    return {
        "record_type": "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY_RESEARCH",
        "company_count": len(results),
        "payment_platform_activity_candidate_count": sum(
            item["payment_platform_activity_candidate"] for item in results
        ),
        "crypto_payment_support_observed_count": sum(
            item["crypto_payment_support_observed"] for item in results
        ),
        "integration_fit_review_candidate_count": sum(
            item["crypto_payment_integration_fit_candidate"] for item in results
        ),
        "companies": results,
        "qualification_effect": "NONE",
        "qualification_usable": False,
        "outreach_sent": False,
        "warnings": [
            "Official-page phrase matches are unreviewed research signals, not proof of live products, adoption, payment volume, or revenue.",
            "Not observing crypto-payment support in the bounded pages fetched is not proof that the company lacks that capability.",
            "Integration-fit candidates require human review of complete product and payment-method documentation.",
            "No procurement, buyer-intent, qualification, score, or outreach state is inferred or changed.",
        ],
    }
