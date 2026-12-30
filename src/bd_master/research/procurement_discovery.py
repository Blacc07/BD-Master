"""Bounded public procurement discovery using the existing free search adapter.

Search snippets are discovery-only. A candidate is created only after the source
page is fetched and an exact supporting excerpt is extracted. Non-company
governance domains must be supplied through an operator-maintained allowlist.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from urllib.parse import urlparse

from bd_master.discovery.web_search import DuckDuckGoSearchProvider
from bd_master.research.commercial_intelligence import (
    OPPORTUNITY_TO_SERVICE,
    build_procurement_candidate,
)
from bd_master.research.first_party import inspect_first_party_page


SERVICE_TERMS = {
    "hft": ("high-frequency trading", "hft", "algorithmic execution", "execution provider", "quantitative execution"),
    "market_making": ("market maker", "market-making", "market making", "liquidity provider"),
    "cex_dex_liquidity": ("liquidity management", "liquidity manager", "liquidity monitoring", "market monitoring", "liquidity provider", "risk assessment"),
    "crypto_payments_integration": ("payment processor", "card issuing", "payment infrastructure",
                                      "stablecoin settlement", "merchant acquiring", "payout infrastructure"),
}
EXTERNAL_TERMS = (
    "external provider", "service provider", "vendor", "partner", "market maker",
    "liquidity provider", "liquidity manager", "payment processor", "issuing partner", "execution provider",
    "submit proposals", "request for proposal", "call for proposals", "call for bids", "rfp", "tender",
)
PROCUREMENT_RULES = (
    ("PROCUREMENT_CANCELLED", ("procurement cancelled", "procurement canceled", "rfp cancelled",
                               "rfp canceled", "tender cancelled", "tender canceled", "tender was cancelled", "tender was canceled")),
    ("PROCUREMENT_CLOSED", ("rfp closed", "tender closed", "submissions are closed",
                            "no longer accepting proposals", "submission deadline has passed",
                            "procurement completed")),
    ("OPEN_RFP", ("request for proposal", " rfp ", "call for proposals", "submit proposals")),
    ("OPEN_TENDER", ("tender", "invitation to tender")),
    ("ACTIVE_VENDOR_SELECTION", ("vendor selection", "select a provider", "evaluate providers",
                                 "reviewing proposals", "proposals received")),
    ("EXPLICIT_EXTERNAL_PARTNER_SEARCH", (
        "seeking an external", "seeks an external", "looking for an external",
        "seeking a provider", "seeks a provider", "looking for a provider",
        "seeking market makers", "seeking a liquidity provider", "seeking a liquidity manager",
        "seeks an external liquidity manager", "seeking an external payment processor",
        "seeks an external payment processor", "looking for an external payment processor",
        "seeking a payment processor",
    )),
    ("MANDATE_AUTHORIZED_CONTINGENT", ("authorize negotiations", "authorise negotiations",
                                       "authorized to negotiate", "authorised to negotiate",
                                       "authority to negotiate", "contingent mandate")),
    ("EXISTING_PROVIDER", ("existing provider", "current provider", "market-making agreement",
                           "market maker agreement", "appointed provider", "selected provider",
                           "official market making partner", "official market-making partner",
                           "market making partner", "market-making partner",
                           "appointed market maker", "selected market maker",
                           "agreement for market making services")),
)


def _trusted_hosts(official_website: str, trusted_domains: tuple[str, ...]) -> set[str]:
    official = urlparse(official_website)
    if official.scheme != "https" or not official.hostname or official.username or official.password:
        raise ValueError("Company website must be a credential-free HTTPS URL")
    hosts = {official.hostname.lower().removeprefix("www.")}
    for item in trusted_domains:
        value = item.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        if not value or any(char in value for char in "@?#"):
            raise ValueError("Trusted source domains must be hostnames only")
        hosts.add(value.removeprefix("www."))
    return hosts



ACTIVE_LIQUIDITY_TERMS = (
    "active liquidity management", "manage liquidity", "managing liquidity",
    "liquidity manager", "liquidity provider", "provide liquidity",
    "liquidity operations", "cross-venue liquidity management",
)
LIQUIDITY_MONITORING_TERMS = (
    "market monitoring", "liquidity monitoring", "market risk monitoring",
    "monitoring active markets", "market-risk monitoring",
)
LIQUIDITY_ADVISORY_TERMS = (
    "risk assessment", "liquidity advisory", "risk advisory", "risk consulting",
)
LIQUIDITY_STRATEGY_TERMS = (
    "liquidity strategy", "treasury liquidity strategy", "liquidity allocation strategy",
)


def _liquidity_subcategory(text: str) -> str:
    lowered = text.casefold()
    if any(term in lowered for term in ACTIVE_LIQUIDITY_TERMS):
        return "ACTIVE_LIQUIDITY_MANAGEMENT"
    if any(term in lowered for term in LIQUIDITY_STRATEGY_TERMS):
        return "LIQUIDITY_STRATEGY"
    if any(term in lowered for term in LIQUIDITY_MONITORING_TERMS):
        return "LIQUIDITY_MONITORING"
    if any(term in lowered for term in LIQUIDITY_ADVISORY_TERMS):
        return "LIQUIDITY_ADVISORY"
    return "UNKNOWN"


def _matches_service(text: str, opportunity_type: str) -> bool:
    lowered = text.casefold()
    return any(term in lowered for term in SERVICE_TERMS[opportunity_type])


def _classify_status(text: str) -> str:
    lowered = " " + re.sub(r"\s+", " ", text.casefold()) + " "
    if not any(term in lowered for term in EXTERNAL_TERMS):
        return "UNKNOWN"
    for status, phrases in PROCUREMENT_RULES:
        if any(phrase in lowered for phrase in phrases):
            return status
    if any(term in lowered for term in ("identified need", "operational problem", "liquidity problem",
                                        "payment limitation", "execution gap")):
        return "NEED_IDENTIFIED_NO_PROCUREMENT"
    return "UNKNOWN"


def _supporting_excerpt(text: str, opportunity_type: str) -> str | None:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    required = SERVICE_TERMS[opportunity_type]
    external = EXTERNAL_TERMS
    candidates = []
    for sentence in sentences:
        excerpt = " ".join(sentence.split()).strip()
        lowered = excerpt.casefold()
        if (len(excerpt) >= 25 and any(term in lowered for term in required)
                and any(term in lowered for term in external)):
            candidates.append(excerpt[:1000])
    return candidates[0] if candidates else None


def _extract_budget(text: str) -> dict:
    """Extract explicit budget values without estimating missing amounts."""
    normalized = " ".join(text.split())
    if re.search(r"\bno\s+(?:fixed|specified|set)\s+budget\b|\bbudget\s+(?:is\s+)?not\s+(?:fixed|specified|set)\b", normalized, re.I):
        return {"budget_amount": None, "budget_currency": None, "budget_status": "NO_FIXED_BUDGET"}
    currency = r"(?:USD|USDC|USDT|EUR|GBP|BTC|ETH|SOL|LDO|\$|€|£)"
    amount = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*(?:k|m|bn|million|billion))?"
    patterns = (re.compile(rf"(?P<currency>{currency})\s*(?P<amount>{amount})", re.I), re.compile(rf"(?P<amount>{amount})\s*(?P<currency>{currency})", re.I))
    for pattern in patterns:
        match = pattern.search(normalized)
        if match:
            return {"budget_amount": match.group("amount"), "budget_currency": match.group("currency").upper(), "budget_status": "EXPLICIT_AMOUNT"}
    if re.search(r"\bbudget\b|\bfunding\b|\bexpenses?\b|\bcompensation\b|\bremuneration\b", normalized, re.I):
        return {"budget_amount": None, "budget_currency": None, "budget_status": "BUDGET_MENTIONED_AMOUNT_UNCLEAR"}
    return {"budget_amount": None, "budget_currency": None, "budget_status": None}


def _extract_deadline(text: str) -> str | None:
    """Parse a date only when it appears in an explicit submission-deadline clause."""
    clause = re.search(r"(?:submission|proposal|application|bid|response)\s+(?:deadline|due|must be received|closes?)[^.\n]{0,120}", text, re.I)
    if not clause:
        return None
    fragment = clause.group(0)
    patterns = (r"\b20\d{2}-\d{2}-\d{2}\b", r"\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}\b", r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}\b")
    formats = ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y", "%B %d %Y")
    for pattern in patterns:
        match = re.search(pattern, fragment, re.I)
        if match:
            for fmt in formats:
                try:
                    return datetime.strptime(match.group(0), fmt).date().isoformat()
                except ValueError:
                    pass
    return None

def discover_procurement_candidates(
    *,
    company_id: str,
    company_name: str,
    official_website: str,
    opportunity_type: str,
    trusted_source_domains: tuple[str, ...] = (),
    provider: DuckDuckGoSearchProvider | None = None,
    max_queries: int = 5,
    max_results_per_query: int = 5,
    max_pages: int = 10,
) -> dict:
    """Discover and inspect bounded procurement pages; return unreviewed candidates."""
    if opportunity_type not in OPPORTUNITY_TO_SERVICE:
        raise ValueError("Unsupported opportunity type")
    if not 1 <= max_queries <= 5 or not 1 <= max_results_per_query <= 10 or not 1 <= max_pages <= 10:
        raise ValueError("Research limits exceed the bounded procurement research policy")
    trusted = _trusted_hosts(official_website, trusted_source_domains)
    service_id = OPPORTUNITY_TO_SERVICE[opportunity_type]
    # The four opportunity types have distinct procurement vocabulary.
    terms = SERVICE_TERMS[opportunity_type]
    queries = [f'"{company_name}" "{term}" RFP OR tender OR "external provider"' for term in terms[:max_queries]]
    searcher = provider or DuckDuckGoSearchProvider()
    discovered = []
    skipped_untrusted = 0
    inspected = 0
    errors = []
    seen_urls = set()
    for query in queries[:max_queries]:
        try:
            results = searcher.search(query, limit=max_results_per_query)
        except Exception as exc:
            errors.append({"stage": "search", "error": type(exc).__name__})
            continue
        for result in results:
            url = result.get("url")
            if not isinstance(url, str):
                continue
            parsed = urlparse(url)
            try:
                port = parsed.port
            except ValueError:
                continue
            host = (parsed.hostname or "").lower().removeprefix("www.")
            # Deduplicate every URL before allowlist accounting. The same
            # untrusted search result may appear in several query responses;
            # it must count once and must never consume the page-fetch budget.
            if url in seen_urls:
                continue
            seen_urls.add(url)
            if (parsed.scheme != "https" or host not in trusted or parsed.username
                    or parsed.password or port not in (None, 443)):
                skipped_untrusted += 1
                continue
            if inspected >= max_pages:
                break
            inspected += 1
            try:
                page = inspect_first_party_page(f"https://{host}", url, "company")
            except Exception as exc:
                errors.append({"stage": "page_fetch", "url": url, "error": type(exc).__name__})
                continue
            page_text = page.get("text", "")
            if not isinstance(page_text, str) or not page_text:
                continue
            evidence_text = f"{str(page.get('page_title') or '').strip()}. {page_text}".strip()
            excerpt = _supporting_excerpt(evidence_text, opportunity_type)
            if not excerpt:
                continue
            status = _classify_status(evidence_text)
            publication_date = page.get("published_at")
            if status in {"OPEN_RFP", "OPEN_TENDER", "ACTIVE_VENDOR_SELECTION",
                          "EXPLICIT_EXTERNAL_PARTNER_SEARCH"} and publication_date:
                try:
                    published = datetime.fromisoformat(publication_date.replace("Z", "+00:00"))
                    if published.tzinfo is None:
                        published = published.replace(tzinfo=timezone.utc)
                    if (datetime.now(timezone.utc) - published.astimezone(timezone.utc)).days > 90:
                        status = "HISTORICAL"
                except (TypeError, ValueError):
                    publication_date = None
            service_attribution = _matches_service(excerpt, opportunity_type)
            opportunity_subcategory = (
                _liquidity_subcategory(evidence_text)
                if opportunity_type == "cex_dex_liquidity" else "UNKNOWN"
            )
            if (opportunity_type == "cex_dex_liquidity"
                    and opportunity_subcategory in {"LIQUIDITY_MONITORING", "LIQUIDITY_ADVISORY"}
                    and not any(term in evidence_text.casefold() for term in ACTIVE_LIQUIDITY_TERMS)):
                service_attribution = False
            same_company_domain = host in {
                urlparse(official_website).hostname.lower().removeprefix("www."),
            }
            verified_domain = host in trusted
            # An allowlisted forum proves that the source host is trusted for
            # this company; it does not prove that every thread on that host is
            # about this company. Require the target's exact name in the fetched
            # page before attributing the procurement event to that buyer.
            company_mentioned = bool(
                isinstance(company_name, str) and company_name.strip()
                and re.search(
                    r"(?<![a-z0-9])" + re.escape(company_name.strip()) + r"(?![a-z0-9])",
                    page_text, re.IGNORECASE,
                )
            )
            company_attribution_verified = verified_domain and company_mentioned
            candidate = build_procurement_candidate(
                company_id=company_id,
                service_id=service_id,
                title=page.get("page_title") or result.get("title") or "Public procurement research candidate",
                procurement_status=status,
                source_url=page["source_url"],
                excerpt=excerpt,
                observed_at=page["retrieved_at"],
                publication_date=publication_date,
                buyer_entity=company_name if company_attribution_verified else None,
                source_verified=verified_domain,
                company_attribution_verified=company_attribution_verified,
                service_attribution_verified=service_attribution,
                external_provider_required=True if status in {
                    "OPEN_RFP", "OPEN_TENDER", "ACTIVE_VENDOR_SELECTION",
                    "EXPLICIT_EXTERNAL_PARTNER_SEARCH", "MANDATE_AUTHORIZED_CONTINGENT",
                } else None,
            )
            candidate.update(_extract_budget(evidence_text))
            candidate["submission_deadline"] = _extract_deadline(evidence_text)
            candidate["opportunity_type"] = opportunity_type
            candidate["service_attribution_verified"] = service_attribution
            candidate["opportunity_subcategory"] = opportunity_subcategory
            candidate["service_attribution_reason"] = (
                "EXPLICIT_ACTIVE_LIQUIDITY_MANAGEMENT_SCOPE"
                if service_attribution and opportunity_type == "cex_dex_liquidity"
                else "MONITORING_OR_ADVISORY_ONLY_NOT_ACTIVE_MANAGEMENT"
                if opportunity_type == "cex_dex_liquidity" and not service_attribution
                else "SERVICE_TERMS_FOUND" if service_attribution else "UNKNOWN"
            )
            candidate["procurement_type"] = {
                "OPEN_RFP": "RFP", "OPEN_TENDER": "TENDER",
                "ACTIVE_VENDOR_SELECTION": "VENDOR_SELECTION",
                "EXPLICIT_EXTERNAL_PARTNER_SEARCH": "EXTERNAL_PARTNER_SEARCH",
                "MANDATE_AUTHORIZED_CONTINGENT": "CONTINGENT_MANDATE",
                "EXISTING_PROVIDER": "EXISTING_PROVIDER",
                "PROCUREMENT_CLOSED": "CLOSED_PROCUREMENT",
                "PROCUREMENT_CANCELLED": "CANCELLED_PROCUREMENT",
                "HISTORICAL": "HISTORICAL_PROCUREMENT",
            }.get(status, "UNCLASSIFIED")
            candidate["search_result_title"] = result.get("title")
            candidate["search_result_snippet"] = result.get("snippet", "")
            candidate["source_domain"] = host
            candidate["source_domain_is_company_domain"] = same_company_domain
            candidate["source_domain_allowlisted"] = verified_domain
            candidate["qualification_effect"] = "NONE"
            discovered.append(candidate)
        if inspected >= max_pages:
            break
    return {
        "record_type": "PROCUREMENT_RESEARCH_CANDIDATES",
        "company_id": company_id,
        "company_name": company_name,
        "opportunity_type": opportunity_type,
        "service_id": service_id,
        "query_count": min(len(queries), max_queries),
        "pages_inspected": inspected,
        "skipped_untrusted_results": skipped_untrusted,
        "candidate_count": len(discovered),
        "candidates": discovered,
        "errors": errors,
        "persisted": False,
        "qualification_effect": "NONE",
        "safety": {
            "search_snippets_are_not_evidence": True,
            "only_allowlisted_https_sources_fetched": True,
            "non_company_forums_require_operator_allowlist": True,
            "candidates_require_human_review": True,
            "external_buying_mandate_gate_bypassed": False,
            "outreach_sent": False,
        },
    }
