"""Research observable HFT, market-quality and payment-platform activity on official sites.

All findings are bounded, source-attributed and unreviewed. They do not
manufacture buyer intent, infer absent capabilities, or qualify a company.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bd_master.research.first_party import fetch_discovered_research_pages
from bd_master.research.hft_activity import assess_hft_first_party_observation
from bd_master.research.liquidity_need import detect_liquidity_need_candidate
from bd_master.research.crypto_payment_activity import assess_crypto_payment_first_party_observation
from bd_master.research.contact_discovery import discover_company_contact_channels
from bd_master.research.people_discovery import extract_company_people_candidates
from bd_master.research.company_prospect_report import build_company_prospect_report
from bd_master.models import Pipeline
from bd_master.new_company_research import research_candidate as research_new_company_domain_candidate

_CATEGORIES = ["market_activity", "payment_infrastructure", "decision_makers"]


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
    """Assess bounded official-site pages for observable activity and measurable weakness clues."""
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
            "company_id": company_id,
            "company_name": name,
            "official_website": website,
            "source_status": "UNAVAILABLE",
            "pages_attempted": 0,
            "pages_fetched": 0,
            "pages_assessed": 0,
            "hft_activity_findings": [],
            "market_making_activity_findings": [],
            "other_trading_activity_findings": [],
            "market_quality_findings": [],
            "market_expansion_findings": [],
            "payment_platform_activity_findings": [],
            "crypto_payment_support_findings": [],
            "integration_fit_review_candidates": [],
            "decision_maker_required": True,
            "decision_maker_found": False,
            "decision_maker_candidates": [],
            "decision_maker_errors": [],
            "errors": [],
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
                        item["errors"].append({
                            "source_url": record.get("url"),
                            "error_type": "FIRST_PARTY_PAGE_FETCH_FAILED",
                        })
                        continue
                    raw = record.get("observation")
                    if not isinstance(raw, dict):
                        continue
                    if category == "decision_makers":
                        try:
                            people = extract_company_people_candidates(
                                official_website=website,
                                company_name=name,
                                page=raw,
                            )
                            item["decision_maker_candidates"].extend(
                                people.get("candidates") or []
                            )
                        except (TypeError, ValueError) as exc:
                            item["decision_maker_errors"].append({
                                "source_url": raw.get("source_url"),
                                "error_type": type(exc).__name__,
                            })
                        continue
                    obs = _assessment_observation(raw)
                    item["pages_assessed"] += 1
                    try:
                        if category == "market_activity":
                            hft = assess_hft_first_party_observation(obs, official_website=website)
                            hft_findings = [
                                finding for finding in hft["findings"]
                                if finding.get("activity_category") == "HIGH_FREQUENCY_TRADING"
                            ]
                            market_making_findings = [
                                finding for finding in hft["findings"]
                                if finding.get("activity_category") in {"MARKET_MAKING", "LIQUIDITY_PROVISION"}
                            ]
                            other_trading_findings = [
                                finding for finding in hft["findings"]
                                if finding.get("activity_category") in {"PROPRIETARY_TRADING", "ELECTRONIC_TRADING"}
                            ]
                            for key, selected in (
                                ("hft_activity_findings", hft_findings),
                                ("market_making_activity_findings", market_making_findings),
                                ("other_trading_activity_findings", other_trading_findings),
                            ):
                                if selected:
                                    item[key].append({
                                        "source_url": hft["source_url"],
                                        "page_title": hft["page_title"],
                                        "retrieved_at": hft["retrieved_at"],
                                        "assessment": hft["assessment"],
                                        "findings": selected,
                                        "qualification_usable": False,
                                    })
                            liquidity = detect_liquidity_need_candidate(obs, official_website=website)
                            for finding in liquidity["findings"]:
                                category_name = finding.get("signal_category")
                                if category_name == "LIQUIDITY_QUALITY_PROBLEM":
                                    item["market_quality_findings"].append(finding)
                                elif category_name in {"TOKEN_LAUNCH_OR_LISTING", "CEX_DEX_VENUE_EXPANSION"}:
                                    item["market_expansion_findings"].append(finding)
                        elif category == "payment_infrastructure":
                            payment_obs = {
                                **obs,
                                "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
                            }
                            payment = assess_crypto_payment_first_party_observation(
                                payment_obs, official_website=website,
                            )
                            finding = {
                                "source_url": payment["source_url"],
                                "page_title": payment["page_title"],
                                "retrieved_at": payment["retrieved_at"],
                                "assessment": payment["assessment"],
                                "findings": payment["findings"],
                                "review_status": "UNREVIEWED",
                                "qualification_usable": False,
                            }
                            if payment["payment_platform_activity_found"] and payment["merchant_or_b2b_activity_found"]:
                                item["payment_platform_activity_findings"].append(finding)
                            if payment["crypto_payment_support_found"]:
                                item["crypto_payment_support_findings"].append(finding)
                            if payment["potential_crypto_payment_integration_fit"]:
                                item["integration_fit_review_candidates"].append(finding)
                    except (ValueError, TypeError, KeyError) as exc:
                        item["errors"].append({
                            "source_url": raw.get("source_url"),
                            "error_type": type(exc).__name__,
                        })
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

        unique_people = {}
        for person in item["decision_maker_candidates"]:
            if not isinstance(person, dict):
                continue
            person_key = person.get("person_key") or (
                str(person.get("full_name") or "").casefold(),
                str(person.get("observed_title") or "").casefold(),
            )
            unique_people.setdefault(person_key, person)
        item["decision_maker_candidates"] = list(unique_people.values())[:20]
        item["decision_maker_candidate_count"] = len(item["decision_maker_candidates"])
        item["hft_activity_observed"] = bool(item["hft_activity_findings"])
        item["market_making_activity_observed"] = bool(item["market_making_activity_findings"])
        item["other_trading_activity_observed"] = bool(item["other_trading_activity_findings"])
        item["trading_activity_observed"] = bool(
            item["hft_activity_findings"] or item["market_making_activity_findings"]
            or item["other_trading_activity_findings"]
        )
        item["market_quality_concern_observed"] = bool(item["market_quality_findings"])
        item["market_expansion_activity_observed"] = bool(item["market_expansion_findings"])
        item["payment_platform_activity_observed"] = bool(item["payment_platform_activity_findings"])
        item["crypto_payment_support_observed"] = bool(item["crypto_payment_support_findings"])
        item["crypto_payment_support_not_observed_in_reviewed_pages"] = bool(
            item["integration_fit_review_candidates"] and not item["crypto_payment_support_findings"]
        )
        item["activity_based_service_fit_candidate"] = bool(
            item["hft_activity_observed"]
            or item["market_quality_concern_observed"]
            or bool(item["integration_fit_review_candidates"])
        )
        item["service_provider_or_competitor_candidate"] = bool(
            item["crypto_payment_support_observed"]
            or item["market_making_activity_observed"]
        )
        item["business_weaknesses"] = [
            {
                "signal_code": "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN",
                "severity": "REQUIRES_MARKET_DATA_CORROBORATION",
                "observed_value": finding.get("signal_phrase"),
                "source_url": finding.get("source_url"),
                "excerpt": finding.get("excerpt"),
                "observed_at": finding.get("retrieved_at"),
                "qualification_usable": False,
                "interpretation": (
                    "Company-published concern only. Corroborate against exact asset, pair, "
                    "venue, depth, spread and observation-window metrics before qualification."
                ),
            }
            for finding in item["market_quality_findings"]
        ]
        item["research_context"] = [
            label for condition, label in (
                (item["market_quality_concern_observed"], "FIRST_PARTY_MARKET_QUALITY_CONCERN"),
                (item["hft_activity_observed"], "FIRST_PARTY_HFT_ACTIVITY"),
                (item["market_making_activity_observed"], "FIRST_PARTY_MARKET_MAKING_ACTIVITY"),
                (item["integration_fit_review_candidates"], "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY"),
                (item["market_expansion_activity_observed"], "FIRST_PARTY_MARKET_EXPANSION_ACTIVITY"),
                (item["service_provider_or_competitor_candidate"], "EXISTING_SERVICE_PROVIDER_OR_COMPETITOR_ACTIVITY"),
            ) if condition
        ]
        if not item["research_context"]:
            item["research_context"] = ["NO_RELEVANT_FIRST_PARTY_SERVICE_ACTIVITY"]
        item["missing_capability_inferred"] = False
        item["qualification_effect"] = "NONE"
        item["qualification_usable"] = False
        results.append(item)

    results.sort(key=lambda x: x["company_name"].casefold())
    return {
        "record_type": "REGISTERED_COMPANY_ACTIVITY_SERVICE_FIT_RESEARCH",
        "company_count": len(results),
        "companies": results,
        "activity_based_service_fit_candidate_count": sum(x["activity_based_service_fit_candidate"] for x in results),
        "service_provider_activity_count": sum(x["service_provider_or_competitor_candidate"] for x in results),
        "qualification_effect": "NONE",
        "qualification_usable": False,
        "outreach_sent": False,
        "warnings": [
            "Official-site phrase matches are unreviewed activity clues, not proof of current scale, market weakness or revenue.",
            "Market-quality phrases require exact asset, pair, venue, depth, spread and observation-window corroboration.",
            "HFT requires independent company-account and trading-activity verification.",
            "Not observing crypto-payment support in the pages reviewed is not proof that the capability is absent.",
            "No outreach, trading, custody or payment execution is performed.",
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
    """Load registered company identities and research their official websites."""
    return research_registered_company_services(load_registered_companies(database_path, limit=limit), max_companies=limit)


def load_unreviewed_company_identity_candidates(
    database_path: str, *, limit: int = 50, pipeline: str | None = None,
) -> list[dict]:
    """Load first-party JSON-LD identity candidates without promoting them to companies."""
    import sqlite3
    import json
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
        "activity_based_service_fit_candidate_count": service_report["activity_based_service_fit_candidate_count"],
        "service_provider_activity_count": service_report["service_provider_activity_count"],
        "source_status_counts": {
            status: sum(company.get("source_status") == status for company in service_report["companies"])
            for status in ("OK", "PARTIAL", "UNAVAILABLE", "NO_MATCHING_PAGES")
        },
        "pages_attempted": sum(company.get("pages_attempted", 0) for company in service_report["companies"]),
        "pages_fetched": sum(company.get("pages_fetched", 0) for company in service_report["companies"]),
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
    report["identity_research"] = {
        "identity_candidates_loaded": len(identities),
        "company_records_created": 0,
        "identity_approval_required_for_company_registration": True,
        "qualification_effect": "NONE",
    }
    report["qualification_effect"] = "NONE"
    report["qualification_usable"] = False
    report["outreach_sent"] = False
    return report


def research_unreviewed_domain_candidates(
    database_path: str, *, limit: int = 50, actor: str = "domain_prospect_research",
    pipeline: str | None = None, refresh_after_days: int = 7,
) -> dict:
    """Research oldest unreviewed candidates first, skipping those inside the refresh window."""
    import sqlite3
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if isinstance(refresh_after_days, bool) or not isinstance(refresh_after_days, int) or not 1 <= refresh_after_days <= 90:
        raise ValueError("refresh_after_days must be between 1 and 90")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor must be a non-empty string")
    selected_pipeline = Pipeline(pipeline).value if pipeline is not None else None
    now = datetime.now(timezone.utc)
    connection = sqlite3.connect(database_path)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='new_company_candidates'"
        ).fetchone()
        if not exists:
            return {
                "candidate_count": 0, "researched_count": 0,
                "identity_candidates_found": 0, "fetch_failed_count": 0,
                "results": [], "persisted": True, "qualification_effect": "NONE",
                "outreach_sent": False,
            }
        rows = connection.execute("""
            SELECT candidate_id FROM new_company_candidates
            WHERE status='DOMAIN_MENTION_CANDIDATE'
              AND review_status='UNREVIEWED'
              AND qualification_usable=0
              AND (? IS NULL OR pipeline=?)
            ORDER BY candidate_id ASC
        """, (selected_pipeline, selected_pipeline)).fetchall()
        try:
            latest_observations = {
                row[0]: row[1]
                for row in connection.execute("""
                    SELECT candidate_id,MAX(retrieved_at)
                    FROM new_company_domain_observations
                    GROUP BY candidate_id
                """).fetchall()
            }
        except sqlite3.OperationalError:
            latest_observations = {}
        candidate_ids = []
        for row in rows:
            candidate_id = row[0]
            retrieved_at = latest_observations.get(candidate_id)
            if retrieved_at:
                try:
                    observed = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
                    if observed.tzinfo is not None and observed.utcoffset() is not None:
                        age = now - observed.astimezone(timezone.utc)
                        if age < timedelta(days=refresh_after_days) and age >= timedelta(minutes=-5):
                            continue
                except (ValueError, TypeError):
                    pass
            candidate_ids.append(candidate_id)
            if len(candidate_ids) >= limit:
                break
    finally:
        connection.close()
    results = [
        research_new_company_domain_candidate(
            database_path, candidate_id, persist=True, actor=actor,
            refresh_after_days=refresh_after_days,
        )
        for candidate_id in candidate_ids
    ]
    return {
        "candidate_count": len(candidate_ids),
        "researched_count": sum(
            item.get("status") in {"FETCHED_UNREVIEWED", "SKIPPED_RECENTLY_RESEARCHED"}
            for item in results
        ),
        "identity_candidates_found": sum(
            item.get("identity_candidates_persisted", item.get("identity_candidates_available", 0))
            for item in results
        ),
        "fetch_failed_count": sum(item.get("status") == "FETCH_FAILED" for item in results),
        "results": results,
        "persisted": True,
        "qualification_effect": "NONE",
        "outreach_sent": False,
    }
