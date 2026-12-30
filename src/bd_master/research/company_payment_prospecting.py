"""Bounded first-party crypto-payment and potential-buyer research for attributed companies.

This layer inspects official payment/integration pages only. It separates companies
already describing payment infrastructure from businesses explicitly evaluating
or procuring crypto-payment integrations. Findings remain unreviewed and cannot
change qualification or purchase-intent state.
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
            "payment_provider_findings": [],
            "potential_buyer_findings": [],
            "buyer_context_findings": [],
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
                # Adapt the canonical page-observation schema without upgrading its
                # UNREVIEWED status or NONE qualification effect.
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
                    "business_payment_language_found": assessment["business_payment_language_found"],
                    "buyer_fit_status": assessment["buyer_fit_status"],
                    "findings": assessment["findings"],
                    "buyer_fit_signals": assessment["buyer_fit_signals"],
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                }
                if assessment["business_payment_language_found"]:
                    company_result["payment_provider_findings"].append(finding)
                if assessment["explicit_payment_integration_intent"]:
                    company_result["potential_buyer_findings"].append(finding)
                elif assessment["buyer_fit_signal_count"]:
                    company_result["buyer_context_findings"].append(finding)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            company_result["source_status"] = "UNAVAILABLE"
            company_result["error_type"] = type(exc).__name__
        company_result["payment_provider_candidate"] = bool(company_result["payment_provider_findings"])
        company_result["potential_crypto_payment_buyer"] = bool(company_result["potential_buyer_findings"])
        company_result["buyer_context_candidate"] = bool(company_result["buyer_context_findings"])
        company_result["purchase_intent_confirmed"] = False
        company_result["qualification_effect"] = "NONE"
        company_result["qualification_usable"] = False
        results.append(company_result)

    return {
        "record_type": "FIRST_PARTY_CRYPTO_PAYMENT_COMPANY_RESEARCH",
        "company_count": len(results),
        "payment_provider_candidate_count": sum(item["payment_provider_candidate"] for item in results),
        "potential_buyer_count": sum(item["potential_crypto_payment_buyer"] for item in results),
        "buyer_context_company_count": sum(item["buyer_context_candidate"] for item in results),
        "companies": results,
        "purchase_intent_confirmed": False,
        "qualification_effect": "NONE",
        "qualification_usable": False,
        "outreach_sent": False,
        "warnings": [
            "Official-page phrase matches are unreviewed research leads, not proof of live products, adoption, procurement or buyer intent.",
            "Existing crypto-payment providers and potential buyers are reported separately.",
            "Only explicit payment-integration or vendor-selection language creates a potential-buyer finding.",
            "Missing payment language is not evidence that a company lacks payment capability.",
        ],
    }
