"""Evidence-gated attribution between a discovered token and a company.

Only exact contract-address evidence published on the company's official domain
can establish a verified token-to-company relationship. Names and tickers never
establish attribution. The resulting record is attribution evidence, not proof
of beneficial ownership, buyer intent, or a commercial mandate.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from bd_master.research.first_party import fetch_discovered_research_pages


_EVM = re.compile(r"^0x[a-fA-F0-9]{40}$")
_SOLANA = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_CHAIN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_ROLE_TERMS = {
    "ISSUER": r"(issued|issues|issuer|issuance)",
    "DEVELOPER": r"(developed|develops|developer|built|builds)",
    "OPERATOR": r"(operates|operator|operated|maintains|maintained)",
}


class TokenCompanyAttributionError(ValueError):
    """Attribution evidence is missing, unsafe, or insufficient."""


def _host(url: str, label: str) -> str:
    if not isinstance(url, str):
        raise TokenCompanyAttributionError(f"{label} must be a URL")
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise TokenCompanyAttributionError(f"{label} must be a safe HTTPS URL") from exc
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or port not in (None, 443)):
        raise TokenCompanyAttributionError(f"{label} must be a safe HTTPS URL")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def verify_token_company_attribution(
    *,
    company_name: str,
    official_website: str,
    source_page_url: str,
    source_page_title: str,
    excerpt: str,
    observed_at: str,
    chain_id: str,
    token_address: str,
) -> dict:
    """Verify exact token-address attribution using explicit first-party role text."""
    if not isinstance(company_name, str) or not company_name.strip():
        raise TokenCompanyAttributionError("company_name is required")
    official_host = _host(official_website, "official_website")
    source_host = _host(source_page_url, "source_page_url")
    if source_host != official_host and not source_host.endswith("." + official_host):
        raise TokenCompanyAttributionError("Evidence page is not on the official company domain")
    if not isinstance(source_page_title, str) or not source_page_title.strip():
        raise TokenCompanyAttributionError("source_page_title is required")
    if not isinstance(excerpt, str) or len(excerpt.strip()) < 30 or len(excerpt) > 5000:
        raise TokenCompanyAttributionError("excerpt must contain 30–5,000 characters")
    if not isinstance(observed_at, str):
        raise TokenCompanyAttributionError("observed_at must be timezone-aware ISO-8601")
    try:
        timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TokenCompanyAttributionError("observed_at must be timezone-aware ISO-8601") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise TokenCompanyAttributionError("observed_at must include a timezone")
    if not isinstance(chain_id, str) or not _CHAIN.fullmatch(chain_id.lower()):
        raise TokenCompanyAttributionError("chain_id is invalid")
    if not isinstance(token_address, str) or not (_EVM.fullmatch(token_address) or _SOLANA.fullmatch(token_address)):
        raise TokenCompanyAttributionError("token_address must be an exact supported contract/account address")
    if token_address.lower() not in excerpt.lower():
        raise TokenCompanyAttributionError("excerpt must contain the exact token address")
    if company_name.casefold() not in excerpt.casefold():
        raise TokenCompanyAttributionError("excerpt must explicitly name the company")
    company_pattern = re.escape(company_name.strip())
    roles = []
    for role, terms in _ROLE_TERMS.items():
        company_to_role = re.search(
            rf"\b{company_pattern}\b.{{0,120}}\b{terms}\b", excerpt, re.I
        )
        role_to_company = re.search(
            rf"\b{terms}\b.{{0,120}}\bby\s+{company_pattern}\b", excerpt, re.I
        )
        if company_to_role or role_to_company:
            roles.append(role)
    if not roles:
        raise TokenCompanyAttributionError("excerpt must explicitly connect the named company to its token role")
    return {
        "attribution_status": "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP",
        "company_name": company_name.strip(),
        "official_website": official_website,
        "source_page_url": source_page_url,
        "source_page_title": source_page_title.strip(),
        "excerpt": excerpt.strip(),
        "observed_at": timestamp.isoformat(),
        "chain_id": chain_id.lower(),
        "token_address": token_address.lower() if token_address.startswith("0x") else token_address,
        "company_relationship_roles": roles,
        "ticker_or_name_only_match_used": False,
        "beneficial_ownership_proven": False,
        "purchase_intent_confirmed": False,
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "interpretation": (
            "The exact token address and an explicit company relationship were found "
            "in a first-party page. This supports attribution only; it does not prove "
            "beneficial ownership, operational control, buyer intent, or a mandate."
        ),
    }



def attach_token_company_attributions(
    candidates: list[dict], evidence_records: list[dict]
) -> dict:
    """Attach validated evidence only to one exact chain/address candidate."""
    if not isinstance(candidates, list) or not isinstance(evidence_records, list):
        raise ValueError("candidates and evidence_records must be lists")
    for candidate in candidates:
        if isinstance(candidate, dict):
            if not isinstance(candidate.get("company_attribution"), dict):
                candidate["company_attribution"] = {
                    "attribution_status": "UNVERIFIED",
                    "qualification_effect": "NONE",
                    "qualification_usable": False,
                    "reason": "No validated first-party token-to-company evidence was supplied.",
                }
    attached, rejected = 0, []
    for index, raw in enumerate(evidence_records):
        try:
            evidence = verify_token_company_attribution(**raw)
        except (TypeError, TokenCompanyAttributionError) as exc:
            rejected.append({"index": index, "reason": str(exc)})
            continue
        matches = []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            chain = candidate.get("chain_id")
            address = candidate.get("token_address")
            if (isinstance(chain, str) and chain.lower() == evidence["chain_id"]
                    and isinstance(address, str)
                    and (address.lower() if address.startswith("0x") else address)
                    == evidence["token_address"]):
                matches.append(candidate)
        if len(matches) != 1:
            rejected.append({
                "index": index,
                "reason": "Evidence must match exactly one discovered candidate by chain and full token address.",
                "matching_candidate_count": len(matches),
            })
            continue
        existing = matches[0].get("company_attribution", {})
        if existing.get("attribution_status") == "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP":
            if (existing.get("company_name") != evidence["company_name"]
                    or existing.get("source_page_url") != evidence["source_page_url"]):
                rejected.append({
                    "index": index,
                    "reason": "Conflicting verified company attribution already exists for this token.",
                })
                continue
            continue
        matches[0]["company_attribution"] = evidence
        attached += 1
    return {
        "evidence_records_received": len(evidence_records),
        "attributions_attached": attached,
        "evidence_records_rejected": rejected,
        "company_attribution_verified_count": sum(
            1 for candidate in candidates
            if isinstance(candidate, dict)
            and candidate.get("company_attribution", {}).get("attribution_status")
            == "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP"
        ),
        "qualification_effect": "NONE",
    }



def research_first_party_token_company_attributions(
    candidates: list[dict], company_seeds: list[dict], *, max_pages_per_company: int = 3
) -> dict:
    """Search bounded official-domain token/asset pages for exact candidate addresses."""
    if not isinstance(candidates, list) or not isinstance(company_seeds, list):
        raise ValueError("candidates and company_seeds must be lists")
    if (isinstance(max_pages_per_company, bool)
            or not isinstance(max_pages_per_company, int)
            or not 1 <= max_pages_per_company <= 3):
        raise ValueError("max_pages_per_company must be from 1 to 3")
    evidence_records = []
    research_reports = []
    rejected_seeds = []
    for index, seed in enumerate(company_seeds):
        if not isinstance(seed, dict):
            rejected_seeds.append({"index": index, "reason": "Company seed must be an object"})
            continue
        try:
            company_name = seed["company_name"]
            official_website = seed["official_website"]
            chain_id = seed["chain_id"]
            token_address = seed["token_address"]
            if not isinstance(company_name, str) or not company_name.strip():
                raise ValueError("company_name is required")
            if not isinstance(chain_id, str) or not _CHAIN.fullmatch(chain_id.lower()):
                raise ValueError("Invalid chain_id")
            chain_id = chain_id.lower()
            if not isinstance(token_address, str) or not (
                _EVM.fullmatch(token_address) or _SOLANA.fullmatch(token_address)
            ):
                raise ValueError("token_address must be an exact supported contract/account address")
            matching = [
                candidate for candidate in candidates
                if isinstance(candidate, dict)
                and isinstance(candidate.get("chain_id"), str)
                and candidate["chain_id"].lower() == chain_id
                and isinstance(candidate.get("token_address"), str)
                and (candidate["token_address"].lower()
                     if candidate["token_address"].startswith("0x")
                     else candidate["token_address"]) ==
                    (token_address.lower() if isinstance(token_address, str)
                     and token_address.startswith("0x") else token_address)
            ]
            if len(matching) != 1:
                raise ValueError(
                    "Seed must match exactly one discovered candidate by chain and full token address"
                )
            # Validate the official website before any network request.
            _host(official_website, "official_website")
            batch = fetch_discovered_research_pages(
                official_website,
                max_per_category=max_pages_per_company,
                include_categories=["issuer_asset_registry"],
            )
            page_evidence = []
            for page in batch.get("pages", {}).get("issuer_asset_registry", []):
                observation = page.get("observation") if isinstance(page, dict) else None
                if not isinstance(observation, dict):
                    continue
                body = observation.get("text", "")
                if not isinstance(body, str):
                    continue
                lower_body = body.casefold()
                if token_address.lower() not in lower_body or company_name.casefold() not in lower_body:
                    continue
                address_pos = lower_body.find(token_address.lower())
                company_pos = lower_body.find(company_name.casefold())
                start = min(address_pos, company_pos)
                end = max(
                    address_pos + len(token_address),
                    company_pos + len(company_name),
                )
                if end - start > 1800:
                    continue
                excerpt = body[max(0, start - 250):min(len(body), end + 250)]
                record = {
                    "company_name": company_name,
                    "official_website": official_website,
                    "source_page_url": observation["source_url"],
                    "source_page_title": observation.get("page_title") or "Official token/asset page",
                    "excerpt": excerpt,
                    "observed_at": observation["retrieved_at"],
                    "chain_id": chain_id,
                    "token_address": token_address,
                }
                try:
                    verified = verify_token_company_attribution(**record)
                except TokenCompanyAttributionError:
                    continue
                page_evidence.append(verified)
                evidence_records.append(record)
            research_reports.append({
                "company_name": company_name,
                "official_website": official_website,
                "candidate_pages_attempted": batch.get("candidate_pages_attempted", 0),
                "candidate_pages_fetched": batch.get("candidate_pages_fetched", 0),
                "matching_first_party_evidence_count": len(page_evidence),
                "pages": batch.get("pages", {}),
            })
        except (KeyError, TypeError, ValueError, TokenCompanyAttributionError) as exc:
            rejected_seeds.append({"index": index, "reason": str(exc)})
    attachment = attach_token_company_attributions(candidates, evidence_records)
    return {
        "company_seeds_received": len(company_seeds),
        "company_seeds_rejected": rejected_seeds,
        "company_research_reports": research_reports,
        "evidence_records_discovered": len(evidence_records),
        "attachment": attachment,
        "qualification_effect": "NONE",
        "safety": {
            "official_domain_pages_only": True,
            "maximum_pages_per_company": max_pages_per_company,
            "recursive_crawling": False,
            "paid_services_required": False,
            "purchase_intent_confirmed": False,
        },
    }
