"""Assess HFT, liquidity and crypto-payment signals on registered official company sites.

All outputs are source-linked research candidates. They do not create qualification
evidence, infer missing capabilities, or confirm purchase intent.
"""
from __future__ import annotations

from bd_master.research.first_party import fetch_discovered_research_pages
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.research.liquidity_need import detect_liquidity_need_candidate
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.company_prospect_report import build_company_prospect_report
from bd_master.new_company_research import research_candidate as research_new_company_domain_candidate
from bd_master.models import Pipeline

_CATEGORIES = ["market_activity", "payment_infrastructure"]

def _assessment_observation(raw: dict) -> dict:
    return {
        "purpose": raw.get("purpose"),
        "source_url": raw.get("source_url"),
        "page_title": raw.get("page_title"),
        "extracted_text": raw.get("text", ""),
        "retrieved_at": raw.get("retrieved_at"),
        "status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }

def research_registered_company_services(
    companies: list[dict], *, max_companies: int = 50, max_pages_per_category: int = 2,
) -> dict:
    """Assess bounded official-site pages for service activity and explicit buyer signals."""
    if not isinstance(companies, list):
        raise ValueError("companies must be a list")
    if isinstance(max_companies, bool) or not isinstance(max_companies, int) or not 1 <= max_companies <= 100:
        raise ValueError("max_companies must be between 1 and 100")
    if isinstance(max_pages_per_category, bool) or not isinstance(max_pages_per_category, int) or not 1 <= max_pages_per_category <= 3:
        raise ValueError("max_pages_per_category must be between 1 and 3")
    results, seen = [], set()
    for company in companies:
        if not isinstance(company, dict):
            continue
        name, website = company.get("name"), company.get("website")
        company_id = company.get("company_id")
        if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
            continue
        key = (name.casefold(), website.casefold())
        if key in seen:
            continue
        seen.add(key)
        if len(results) >= max_companies:
            break
        item = {
            "company_id": company_id, "company_name": name, "official_website": website,
            "source_status": "UNAVAILABLE", "pages_attempted": 0, "pages_fetched": 0, "pages_assessed": 0,
            "hft_activity_findings": [], "liquidity_need_findings": [],
            "payment_provider_findings": [], "payment_buyer_findings": [],
            "buyer_context_findings": [], "errors": [],
        }
        try:
            batch = fetch_discovered_research_pages(
                website, max_per_category=max_pages_per_category,
                include_categories=_CATEGORIES,
            )
            item["source_status"] = "OK"
            item["pages_attempted"] = batch["candidate_pages_attempted"]
            item["pages_fetched"] = batch.get("candidate_pages_fetched", 0)
            for category, records in batch.get("pages", {}).items():
                for record in records:
                    if record.get("status") != "FETCHED_UNREVIEWED":
                        item["errors"].append({"source_url": record.get("url"), "error_type": "FIRST_PARTY_PAGE_FETCH_FAILED"})
                        continue
                    raw = record.get("observation")
                    if not isinstance(raw, dict):
                        continue
                    obs = _assessment_observation(raw)
                    item["pages_assessed"] += 1
                    try:
                        if category == "market_activity":
                            hft = assess_hft_first_party_observation(obs, official_website=website)
                            if hft["findings"]:
                                item["hft_activity_findings"].append({
                                    "source_url": hft["source_url"], "page_title": hft["page_title"],
                                    "retrieved_at": hft["retrieved_at"], "assessment": hft["assessment"],
                                    "findings": hft["findings"], "qualification_usable": False,
                                })
                            liquidity = detect_liquidity_need_candidate(obs, official_website=website)
                            if liquidity["findings"]:
                                item["liquidity_need_findings"].append({
                                    "source_url": liquidity["source_url"],
                                    "retrieved_at": liquidity["retrieved_at"],
                                    "status": liquidity["status"], "findings": liquidity["findings"],
                                    "qualification_usable": False,
                                })
                        if category == "payment_infrastructure":
                            payment_obs = {**obs, "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE"}
                            payment = assess_crypto_payment_first_party_observation(
                                payment_obs, official_website=website,
                            )
                            finding = {
                                "source_url": payment["source_url"], "page_title": payment["page_title"],
                                "retrieved_at": payment["retrieved_at"], "assessment": payment["assessment"],
                                "findings": payment["findings"],
                                "buyer_fit_signals": payment["buyer_fit_signals"],
                                "qualification_usable": False,
                            }
                            if payment["business_payment_language_found"]:
                                item["payment_provider_findings"].append(finding)
                            if payment["explicit_payment_integration_intent"]:
                                item["payment_buyer_findings"].append(finding)
                            elif payment["buyer_fit_signal_count"]:
                                item["buyer_context_findings"].append(finding)
                    except (ValueError, TypeError, KeyError) as exc:
                        item["errors"].append({"source_url": raw.get("source_url"), "error_type": type(exc).__name__})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            item["source_status"] = "UNAVAILABLE"
            item["errors"].append({"error_type": type(exc).__name__})
        if item["source_status"] != "UNAVAILABLE":
            if item["errors"]:
                item["source_status"] = "PARTIAL" if item["pages_assessed"] else "UNAVAILABLE"
            elif item["pages_assessed"] == 0:
                item["source_status"] = "NO_MATCHING_PAGES"
            else:
                item["source_status"] = "OK"
        explicit_hft_request = any(
            finding.get("signal_category") == "EXPLICIT_HFT_SERVICE_REQUEST"
            for entry in item["liquidity_need_findings"]
            for finding in entry.get("findings", [])
        )
        explicit_liquidity_request = any(
            finding.get("signal_category") == "EXPLICIT_LIQUIDITY_PARTNER_REQUEST"
            for entry in item["liquidity_need_findings"]
            for finding in entry.get("findings", [])
        )
        item["explicit_hft_buyer_candidate"] = explicit_hft_request
        item["market_making_provider_candidate"] = any(
            any(f.get("direct_market_making_language") for f in entry["findings"])
            for entry in item["hft_activity_findings"]
        )
        item["explicit_liquidity_buyer_candidate"] = explicit_liquidity_request
        item["crypto_payment_provider_candidate"] = bool(item["payment_provider_findings"])
        item["explicit_crypto_payment_buyer_candidate"] = bool(item["payment_buyer_findings"])
        item["buyer_context_candidate"] = bool(item["buyer_context_findings"])
        item["potential_buyer_candidate"] = (
            item["explicit_hft_buyer_candidate"]
            or item["explicit_liquidity_buyer_candidate"]
            or item["explicit_crypto_payment_buyer_candidate"]
        )
        item["service_provider_or_competitor_candidate"] = (
            item["market_making_provider_candidate"] or item["crypto_payment_provider_candidate"]
        )
        liquidity_context = any(
            entry["status"] == "POTENTIAL_LIQUIDITY_NEED_REQUIRES_REVIEW"
            for entry in item["liquidity_need_findings"]
        )
        item["liquidity_need_context_candidate"] = liquidity_context
        if item["potential_buyer_candidate"]:
            item["research_priority_score"] = 80
            item["research_priority_band"] = "HIGH"
            item["research_priority_reason"] = "Explicit first-party HFT/liquidity provider request or payment integration/procurement language"
        elif liquidity_context:
            item["research_priority_score"] = 60
            item["research_priority_band"] = "MEDIUM"
            item["research_priority_reason"] = "First-party liquidity need context without explicit provider procurement"
        elif item["buyer_context_candidate"]:
            item["research_priority_score"] = 40
            item["research_priority_band"] = "LOW"
            item["research_priority_reason"] = "Business model/payment context only"
        elif item["service_provider_or_competitor_candidate"]:
            item["research_priority_score"] = 20
            item["research_priority_band"] = "LOW"
            item["research_priority_reason"] = "Existing service-provider activity; partner/competitor research, not buyer evidence"
        else:
            item["research_priority_score"] = 0
            item["research_priority_band"] = "UNRANKED"
            item["research_priority_reason"] = "No explicit service or buyer signal found"
        item["business_weaknesses"] = []
        item["missing_capability_inferred"] = False
        item["purchase_intent_confirmed"] = False
        item["qualification_effect"] = "NONE"
        item["qualification_usable"] = False
        results.append(item)
    results.sort(key=lambda x: (-x["research_priority_score"], x["company_name"].casefold()))
    return {
        "record_type": "REGISTERED_COMPANY_SERVICE_OPPORTUNITY_RESEARCH",
        "company_count": len(results), "companies": results,
        "potential_buyer_count": sum(x["potential_buyer_candidate"] for x in results),
        "service_provider_candidate_count": sum(x["service_provider_or_competitor_candidate"] for x in results),
        "qualification_effect": "NONE", "qualification_usable": False,
        "purchase_intent_confirmed": False, "outreach_sent": False,
        "priority_score_meaning": "Research ordering only; not buyer probability, qualification score or purchase intent.",
        "warnings": [
            "Official-site phrase matches are unreviewed research signals, not proof of live activity or a paid mandate.",
            "Market-making and payment providers may be competitors or partners, not buyers.",
            "Only explicit liquidity-provider requests or explicit crypto-payment integration/procurement language create potential-buyer candidates.",
            "Token launch, trading venue expansion and general business context are not confirmed buying intent.",
            "No absent feature or capability is inferred from silence or unavailable pages.",
        ],
    }

def load_registered_companies(database_path: str, *, limit: int = 50) -> list[dict]:
    """Read registered company identities only; do not auto-promote domain candidates."""
    import sqlite3
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT company_id,name,website FROM companies WHERE website IS NOT NULL ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()

def research_registered_companies_from_database(database_path: str, *, limit: int = 50) -> dict:
    """Load already-registered company identities and research their official websites."""
    return research_registered_company_services(load_registered_companies(database_path, limit=limit), max_companies=limit)

def load_unreviewed_company_identity_candidates(
    database_path: str, *, limit: int = 50, pipeline: str | None = None,
) -> list[dict]:
    """Load first-party JSON-LD identity candidates without promoting them to companies."""
    import sqlite3
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    selected_pipeline = Pipeline(pipeline).value if pipeline is not None else None
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        required = {"new_company_candidates", "new_company_identity_candidates", "new_company_identity_reviews"}
        if not required.issubset(tables):
            return []
        rows = connection.execute("""
            SELECT i.identity_candidate_id,i.candidate_id,i.company_name,i.legal_name,
                   i.organization_types_json,i.official_website,i.source_url,i.retrieved_at,
                   i.source_type,i.review_status,i.qualification_usable,
                   c.candidate_domain,c.pipeline
            FROM new_company_identity_candidates i
            JOIN new_company_candidates c ON c.candidate_id=i.candidate_id
            LEFT JOIN new_company_identity_reviews r
              ON r.identity_candidate_id=i.identity_candidate_id
            WHERE r.review_id IS NULL
              AND i.review_status='UNREVIEWED'
              AND i.qualification_usable=0
              AND (? IS NULL OR c.pipeline=?)
            ORDER BY i.created_at DESC,i.identity_candidate_id DESC
            LIMIT ?
        """, (selected_pipeline, selected_pipeline, limit)).fetchall()
        import json
        return [
            {**dict(row), "organization_types": json.loads(row["organization_types_json"])}
            for row in rows
        ]
    finally:
        connection.close()


def _assemble_company_service_prospect_report(
    companies: list[dict], *, limit: int, record_type: str,
) -> dict:
    service_report = research_registered_company_services(companies, max_companies=limit)
    contact_reports = []
    for company in companies:
        name, website = company.get("name"), company.get("website")
        if not isinstance(name, str) or not isinstance(website, str):
            continue
        try:
            contact_reports.append(discover_company_contact_channels(
                official_website=website, company_name=name, max_pages=3,
            ))
        except Exception as exc:
            contact_reports.append({
                "company_name": name, "official_website": website,
                "candidate_count": 0, "candidates": [],
                "errors": [{"error_type": type(exc).__name__}],
                "qualification_effect": "NONE", "outreach_sent": False,
            })
    unified = build_company_prospect_report(
        [], contact_reports=contact_reports,
        service_opportunity_reports=[service_report],
    )
    unified["record_type"] = record_type
    unified["service_research"] = {
        "company_count": service_report["company_count"],
        "potential_buyer_count": service_report["potential_buyer_count"],
        "service_provider_candidate_count": service_report["service_provider_candidate_count"],
        "source_status_counts": {
            status: sum(company.get("source_status") == status for company in service_report["companies"])
            for status in ("OK", "PARTIAL", "UNAVAILABLE", "NO_MATCHING_PAGES")
        },
        "pages_attempted": sum(company.get("pages_attempted", 0) for company in service_report["companies"]),
        "pages_fetched": sum(company.get("pages_fetched", 0) for company in service_report["companies"]),
        "priority_score_meaning": service_report["priority_score_meaning"],
        "qualification_effect": "NONE",
    }
    unified["contact_research"] = {
        "company_count": len(contact_reports),
        "channels_found": sum(item.get("candidate_count", 0) for item in contact_reports),
        "pages_inspected": sum(item.get("pages_inspected", 0) for item in contact_reports),
        "companies_with_contact_errors": sum(bool(item.get("errors")) for item in contact_reports),
        "error_count": sum(len(item.get("errors", [])) for item in contact_reports),
        "external_profiles_scraped": False,
        "outreach_sent": False,
    }
    unified["purchase_intent_confirmed"] = False
    unified["qualification_effect"] = "NONE"
    unified["qualification_usable"] = False
    unified["outreach_sent"] = False
    return unified


def build_registered_company_prospect_report(database_path: str, *, limit: int = 50) -> dict:
    """Research registered company websites and published contact routes into one export."""
    companies = load_registered_companies(database_path, limit=limit)
    return _assemble_company_service_prospect_report(
        companies, limit=limit,
        record_type="REGISTERED_COMPANY_UNIFIED_PROSPECT_REPORT",
    )


def build_discovered_domain_prospect_report(
    database_path: str, *, limit: int = 50, pipeline: str | None = None,
) -> dict:
    """Research unreviewed, first-party identity candidates without creating company records."""
    identities = load_unreviewed_company_identity_candidates(
        database_path, limit=limit, pipeline=pipeline,
    )
    companies = [{
        "company_id": None,
        "name": item["company_name"],
        "website": item["official_website"],
    } for item in identities]
    report = _assemble_company_service_prospect_report(
        companies, limit=limit,
        record_type="UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
    )
    identity_by_key = {
        (item["company_name"].casefold(), item["official_website"].casefold()): item
        for item in identities
    }
    for company in report["companies"]:
        identity = identity_by_key.get((
            company["company_name"].casefold(), company["official_website"].casefold()
        ))
        if identity:
            company["company_identity_status"] = "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE"
            company["identity_candidate_id"] = identity["identity_candidate_id"]
            company["domain_candidate_id"] = identity["candidate_id"]
            company["candidate_domain"] = identity["candidate_domain"]
            company["source_pipeline"] = identity["pipeline"]
            company["identity_evidence"] = {
                "source_url": identity["source_url"],
                "retrieved_at": identity["retrieved_at"],
                "source_type": identity["source_type"],
                "legal_name": identity["legal_name"],
                "organization_types": identity["organization_types"],
                "review_status": identity["review_status"],
                "qualification_usable": False,
            }
            if company["company_prospect_status"] == "COMPANY_SERVICE_RESEARCH_ONLY":
                company["company_prospect_status"] = "UNREVIEWED_COMPANY_IDENTITY_RESEARCH_ONLY"
    report["record_type"] = "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH"
    report["identity_research"] = {
        "identity_candidates_loaded": len(identities),
        "company_records_created": 0,
        "identity_approval_required_for_company_registration": True,
        "qualification_effect": "NONE",
    }
    report["qualification_effect"] = "NONE"
    report["qualification_usable"] = False
    report["purchase_intent_confirmed"] = False
    report["outreach_sent"] = False
    return report

def research_unreviewed_domain_candidates(
    database_path: str, *, limit: int = 50, actor: str = "domain_prospect_research",
    pipeline: str | None = None,
) -> dict:
    """Fetch persisted domain candidates and save only unreviewed, non-qualifying identity observations."""
    import sqlite3
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor must be a non-empty string")
    selected_pipeline = Pipeline(pipeline).value if pipeline is not None else None
    connection = sqlite3.connect(database_path)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='new_company_candidates'"
        ).fetchone()
        if not exists:
            return {
                "candidate_count": 0,
                "researched_count": 0,
                "identity_candidates_found": 0,
                "fetch_failed_count": 0,
                "results": [],
                "persisted": True,
                "qualification_effect": "NONE",
                "purchase_intent_confirmed": False,
                "outreach_sent": False,
            }
        rows = connection.execute("""
            SELECT candidate_id FROM new_company_candidates
            WHERE status='DOMAIN_MENTION_CANDIDATE'
              AND review_status='UNREVIEWED'
              AND qualification_usable=0
              AND (? IS NULL OR pipeline=?)
            ORDER BY candidate_id DESC LIMIT ?
        """, (selected_pipeline, selected_pipeline, limit)).fetchall()
        candidate_ids = [row[0] for row in rows]
    finally:
        connection.close()
    results = [
        research_new_company_domain_candidate(
            database_path, candidate_id, persist=True, actor=actor,
        )
        for candidate_id in candidate_ids
    ]
    return {
        "candidate_count": len(candidate_ids),
        "researched_count": sum(item.get("status") in {"FETCHED_UNREVIEWED", "SKIPPED_RECENTLY_RESEARCHED"} for item in results),
        "identity_candidates_found": sum(item.get("identity_candidates_persisted", item.get("identity_candidates_available", 0)) for item in results),
        "fetch_failed_count": sum(item.get("status") == "FETCH_FAILED" for item in results),
        "results": results,
        "persisted": True,
        "qualification_effect": "NONE",
        "purchase_intent_confirmed": False,
        "outreach_sent": False,
    }
