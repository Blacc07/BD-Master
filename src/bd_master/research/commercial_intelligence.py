"""Evidence-first founder, role, procurement and provider intelligence.

This module contains deterministic interpretation helpers only. It does not fetch
external pages, infer missing facts, qualify companies, or perform outreach.
All extracted records remain candidates until reviewed.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import re
from urllib.parse import urlparse

SERVICE_IDS = (
    "hft-market-making",
    "cex-dex-liquidity-management",
    "crypto-payment-infrastructure",
)

ROLE_RULES = {
    "hft": {
        "decision_maker": (
            "founder and ceo", "co-founder and ceo", "founder", "co-founder", "chief executive", "ceo", "chief operating officer",
            "coo", "head of trading", "head of execution", "head of electronic trading",
            "head of quantitative research", "head of markets",
        ),
        "budget_owner": ("chief financial officer", "cfo", "treasury director", "head of treasury"),
        "technical_evaluator": ("chief technology officer", "cto", "quantitative researcher",
                                "quant developer", "trading infrastructure", "low latency"),
        "procurement_contact": ("procurement", "vendor management", "partnerships"),
        "operational_stakeholder": ("trading operations", "execution operations"),
    },
    "market_making": {
        "decision_maker": (
            "founder", "co-founder", "chief executive", "ceo", "foundation executive director",
            "head of markets", "head of market making", "head of token operations",
            "head of growth", "listing partnerships", "growth committee",
        ),
        "budget_owner": ("chief financial officer", "cfo", "head of treasury", "treasury director"),
        "technical_evaluator": ("market structure", "trading infrastructure", "liquidity strategy"),
        "procurement_contact": ("procurement", "vendor selection", "exchange partnerships"),
        "operational_stakeholder": ("dao delegate", "governance contributor", "market operations"),
    },
    "cex_dex_liquidity": {
        "decision_maker": (
            "foundation executive director", "head of liquidity", "head of markets",
            "head of ecosystem", "liquidity committee", "growth committee",
            "protocol operations lead",
        ),
        "budget_owner": ("chief financial officer", "cfo", "head of treasury", "treasury manager"),
        "technical_evaluator": ("defi strategy", "market structure", "protocol operations"),
        "procurement_contact": ("procurement", "vendor selection", "listing partnerships"),
        "operational_stakeholder": ("dao delegate", "governance contributor", "liquidity operations"),
    },
    "crypto_payments_integration": {
        "decision_maker": (
            "founder", "co-founder", "chief executive", "ceo", "chief operating officer",
            "coo", "chief product officer", "cpo", "head of payments", "head of cards",
            "head of issuing", "head of banking partnerships",
        ),
        "budget_owner": ("chief financial officer", "cfo", "treasury director", "settlement lead"),
        "technical_evaluator": ("payments infrastructure", "payment engineering", "cto", "chief technology officer"),
        "procurement_contact": ("procurement", "partnerships", "business development"),
        "operational_stakeholder": ("payments operations", "merchant operations", "payouts"),
    },
}
OPPORTUNITY_TO_SERVICE = {
    "hft": "hft-market-making",
    "market_making": "hft-market-making",
    "cex_dex_liquidity": "cex-dex-liquidity-management",
    "crypto_payments_integration": "crypto-payment-infrastructure",
}

PROCUREMENT_STATUSES = frozenset({
    "OPEN_RFP", "OPEN_TENDER", "ACTIVE_VENDOR_SELECTION",
    "EXPLICIT_EXTERNAL_PARTNER_SEARCH", "MANDATE_AUTHORIZED_CONTINGENT",
    "NEED_IDENTIFIED_NO_PROCUREMENT", "INFERRED_NEED", "EXISTING_PROVIDER",
    "PROCUREMENT_CLOSED", "PROCUREMENT_CANCELLED", "HISTORICAL", "UNKNOWN",
})
BUYING_INTENT_CLASSES = frozenset({
    "ACTIVE_PROCUREMENT", "EXPLICIT_NEED", "MANDATE_AUTHORIZED_CONTINGENT",
    "STRONG_TRIGGER", "INFERRED_NEED", "EXISTING_PROVIDER", "HISTORICAL_NEED",
    "NO_DEMONSTRATED_NEED", "UNKNOWN",
})
SIGNAL_TYPES = frozenset({
    "PROCUREMENT", "EXTERNAL_PARTNER_REQUEST", "TREASURY_AUTHORIZATION",
    "GOVERNANCE_DISCUSSION", "OPERATIONAL_PROBLEM", "FUNDING", "EXPANSION",
    "HIRING", "LEADERSHIP_CHANGE", "PRODUCT_LAUNCH", "EXISTING_PROVIDER",
    "PROVIDER_TERMINATION", "LISTING_ANNOUNCEMENT", "INTERNAL_CAPABILITY_BUILD",
})
PUBLIC_PROFILE_HOSTS = frozenset({
    "linkedin.com", "x.com", "twitter.com", "github.com", "gitlab.com",
    "medium.com", "mirror.xyz", "warpcast.com", "farcaster.xyz",
    "speakerdeck.com", "ethglobal.com", "devpost.com", "lu.ma",
})

CONTACT_CHANNEL_TYPES = frozenset({
    "OFFICIAL_WORK_EMAIL", "OFFICIAL_CONTACT_FORM", "OFFICIAL_TELEGRAM",
    "OFFICIAL_X_PROFILE", "PUBLIC_LINKEDIN_PROFILE", "OFFICIAL_BUSINESS_PHONE",
    "OTHER_PUBLIC_BUSINESS_CHANNEL",
})
CONTACT_VERIFICATION_STATES = frozenset({
    "PUBLISHED_BY_COMPANY", "LINKED_FROM_OFFICIAL_DOMAIN",
    "IDENTITY_MATCH_CONFIRMED", "DOMAIN_CHECKED_ONLY", "UNVERIFIED",
    "STALE", "CONTRADICTED",
})
PROVIDER_STATES = frozenset({
    "NO_PROVIDER_FOUND", "PROVIDER_CONFIRMED_ACTIVE", "PROVIDER_CONFIRMED_FORMER",
    "PROVIDER_STATUS_UNKNOWN", "MULTIPLE_PROVIDERS",
})

ROLE_STATUSES = frozenset({"CURRENT", "FORMER", "UNKNOWN"})
REVIEW_STATES = frozenset({"UNREVIEWED", "APPROVED", "REJECTED"})


def _clean_text(value: object, field: str, maximum: int = 4000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty text")
    value = " ".join(value.split())
    if len(value) > maximum:
        raise ValueError(f"{field} exceeds {maximum} characters")
    return value


def _aware_timestamp(value: object, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _date_or_timestamp(value: object, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        try:
            return datetime.fromisoformat(value.strip()).date().isoformat()
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 date or timezone-aware timestamp") from exc
    return _aware_timestamp(value, field, optional=optional)


def validate_source_url(value: object) -> str:
    url = _clean_text(value, "source_url", 2048)
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("source_url must use standard-port HTTPS") from exc
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or port not in (None, 443):
        raise ValueError("source_url must be an absolute standard-port HTTPS URL without credentials")
    return url


def classify_service_role(title: str, service_id: str) -> dict:
    """Map an observed title to a transparent role category; never infer authority."""
    title = _clean_text(title, "title", 300)
    if service_id == "hft-market-making":
        # One sellable service has two distinct buying motions. Keep both role
        # vocabularies available here; the opportunity type is retained by the
        # caller and must not be inferred from a person's title alone.
        categories = tuple(dict.fromkeys((
            *ROLE_RULES["hft"].keys(), *ROLE_RULES["market_making"].keys(),
        )))
        rules = {
            category: tuple(dict.fromkeys(
                ROLE_RULES["hft"].get(category, ()) +
                ROLE_RULES["market_making"].get(category, ())
            ))
            for category in categories
        }
    elif service_id == "cex-dex-liquidity-management":
        rules = ROLE_RULES["cex_dex_liquidity"]
    elif service_id == "crypto-payment-infrastructure":
        rules = ROLE_RULES["crypto_payments_integration"]
    elif service_id in ROLE_RULES:
        rules = ROLE_RULES[service_id]
    else:
        raise ValueError("Unsupported service ID or opportunity type")
    normalized = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
    matched = []
    for category, phrases in rules.items():
        if any(phrase in normalized for phrase in phrases):
            matched.append(category)
    category = matched[0] if matched else "influencer" if any(
        term in normalized for term in ("advisor", "contributor", "delegate", "maintainer")
    ) else "unknown"
    seniority = (
        "EXECUTIVE" if any(term in normalized for term in ("chief ", " ceo", " cto", " cfo", "founder", "co-founder", "director"))
        else "FUNCTIONAL_LEAD" if any(term in normalized for term in ("head of", "lead", "manager", "committee"))
        else "INDIVIDUAL_CONTRIBUTOR" if category != "unknown" else "UNKNOWN"
    )
    return {
        "observed_title": title,
        "normalized_role": category.upper(),
        "role_category": category,
        "seniority": seniority,
        "relevance_reason": (
            f"Observed title matched the {category.replace('_', ' ')} role dictionary "
            f"for {service_id}."
            if category != "unknown" else
            f"No configured role match for {service_id}; authority remains unknown."
        ),
        "decision_authority_status": "UNKNOWN",
        "role_status": "UNKNOWN",
    }


def classify_procurement_status(status: str, *, external_provider_required: bool | None = None,
                                source_verified: bool = False, company_attribution_verified: bool = False,
                                service_attribution_verified: bool = False) -> dict:
    """Classify buying intent independently from service fit.

    Source and buyer attribution determine whether the procurement event is
    credible. Service attribution separately determines whether it can create
    a BD Master qualification effect.
    """
    if status not in PROCUREMENT_STATUSES:
        raise ValueError("Unsupported procurement status")
    evidence_verified = source_verified is True and company_attribution_verified is True
    service_fit_verified = service_attribution_verified is True
    active = status in {"OPEN_RFP", "OPEN_TENDER", "ACTIVE_VENDOR_SELECTION"}
    explicit = status == "EXPLICIT_EXTERNAL_PARTNER_SEARCH"
    contingent = status == "MANDATE_AUTHORIZED_CONTINGENT"
    if not evidence_verified:
        intent = "UNKNOWN"
        qualification_effect = "NONE"
    elif active:
        intent = "ACTIVE_PROCUREMENT"
        qualification_effect = "REVIEW_REQUIRED" if service_fit_verified else "NONE"
    elif explicit:
        intent = "EXPLICIT_NEED"
        qualification_effect = "REVIEW_REQUIRED" if service_fit_verified else "NONE"
    elif contingent:
        intent = "MANDATE_AUTHORIZED_CONTINGENT"
        qualification_effect = "REVIEW_REQUIRED" if service_fit_verified else "NONE"
    elif status == "EXISTING_PROVIDER":
        intent = "EXISTING_PROVIDER"
        qualification_effect = "NONE"
    elif status in {"PROCUREMENT_CLOSED", "PROCUREMENT_CANCELLED", "HISTORICAL"}:
        intent = "HISTORICAL_NEED"
        qualification_effect = "NONE"
    elif status == "NEED_IDENTIFIED_NO_PROCUREMENT":
        intent = "STRONG_TRIGGER"
        qualification_effect = "NONE"
    elif status == "INFERRED_NEED":
        intent = "INFERRED_NEED"
        qualification_effect = "NONE"
    else:
        intent = "UNKNOWN"
        qualification_effect = "NONE"
    return {
        "procurement_status": status,
        "buying_intent_class": intent,
        "external_provider_required": external_provider_required,
        "source_attribution_verified": evidence_verified,
        "service_attribution_verified": service_fit_verified,
        "qualification_effect": qualification_effect,
        "hard_gate_satisfied": False,
        "reason": (
            "Buying intent is evidence-attributed independently from service fit. "
            "Any qualification effect still requires a matching service and authenticated review; "
            "this classifier never satisfies the external_buying_mandate hard gate."
        ),
    }


def build_procurement_candidate(*, company_id: str, service_id: str, title: str,
                                procurement_status: str, source_url: str,
                                excerpt: str, observed_at: str,
                                publication_date: str | None = None,
                                buyer_entity: str | None = None,
                                requested_deliverables: str | None = None,
                                budget_amount: str | None = None,
                                budget_currency: str | None = None,
                                budget_status: str | None = None,
                                submission_deadline: str | None = None,
                                external_provider_required: bool | None = None,
                                source_verified: bool = False,
                                company_attribution_verified: bool = False,
                                service_attribution_verified: bool = False) -> dict:
    if service_id not in SERVICE_IDS:
        raise ValueError("Unsupported service opportunity")
    status = classify_procurement_status(
        procurement_status,
        external_provider_required=external_provider_required,
        source_verified=source_verified,
        company_attribution_verified=company_attribution_verified,
        service_attribution_verified=service_attribution_verified,
    )
    if external_provider_required not in (None, True, False):
        raise ValueError("external_provider_required must be true, false, or null")
    return {
        "company_id": _clean_text(company_id, "company_id", 128),
        "service_id": service_id,
        "title": _clean_text(title, "title", 500),
        **status,
        # Do not expose a buyer identity unless the company attribution
        # check itself passed. A trusted host or service match is not enough.
        "buyer_entity": (
            _clean_text(buyer_entity, "buyer_entity", 300)
            if buyer_entity and company_attribution_verified is True else None
        ),
        "requested_deliverables": _clean_text(requested_deliverables, "requested_deliverables", 2000) if requested_deliverables else None,
        "budget_amount": _clean_text(budget_amount, "budget_amount", 100) if budget_amount else None,
        "budget_currency": _clean_text(budget_currency, "budget_currency", 20) if budget_currency else None,
        "budget_status": _clean_text(budget_status, "budget_status", 100) if budget_status else None,
        "submission_deadline": _date_or_timestamp(submission_deadline, "submission_deadline", optional=True),
        "source_url": validate_source_url(source_url),
        "supporting_excerpt": _clean_text(excerpt, "excerpt", 4000),
        "publication_date": _date_or_timestamp(publication_date, "publication_date", optional=True),
        "last_verified_at": _aware_timestamp(observed_at, "observed_at"),
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }


def classify_provider_status(status: str) -> dict:
    if status not in PROVIDER_STATES:
        raise ValueError("Unsupported provider status")
    return {
        "provider_status": status,
        "new_business_disposition": (
            "CHECK_INCREMENTAL_SCOPE" if status in {"PROVIDER_CONFIRMED_ACTIVE", "MULTIPLE_PROVIDERS"}
            else "POTENTIAL_REPLACEMENT_OR_EXPANSION" if status == "PROVIDER_CONFIRMED_FORMER"
            else "REVIEW_REQUIRED" if status == "PROVIDER_STATUS_UNKNOWN"
            else "NO_PROVIDER_FOUND_NOT_PROOF_OF_NO_PROVIDER"
        ),
        "qualification_effect": "NONE",
    }


def build_research_queries(company_name: str, service_id: str, official_domain: str | None = None) -> list[str]:
    """Return bounded discovery queries; results must be opened and verified."""
    company = _clean_text(company_name, "company_name", 200)
    if service_id not in SERVICE_IDS:
        raise ValueError("Unsupported service opportunity")
    service_terms = {
        "hft-market-making": ('"market maker"', '"market making services"', '"execution provider"',
                              '"market-making RFP"', '"external trading partner"'),
        "cex-dex-liquidity-management": ('"liquidity management"', '"liquidity provider"',
                                        '"market monitoring RFP"', '"liquidity tender"'),
        "crypto-payment-infrastructure": ('"payment processor"', '"card issuing partner"',
                                          '"stablecoin settlement"', '"payment infrastructure RFP"'),
    }[service_id]
    queries = [f'"{company}" {term}' for term in service_terms]
    if official_domain:
        domain = _clean_text(official_domain, "official_domain", 253).removeprefix("https://").removeprefix("http://").split("/")[0]
        if not re.fullmatch(r"[A-Za-z0-9.-]+", domain):
            raise ValueError("official_domain must be a hostname")
        queries.extend(f"site:{domain} {term}" for term in ("RFP", "tender", '"external provider"', '"service provider"'))
    return queries


def candidate_id(*parts: str) -> str:
    """Stable opaque key for deduplicating a person/company/service relationship."""
    if not parts or any(not isinstance(part, str) or not part.strip() for part in parts):
        raise ValueError("candidate_id requires non-empty string parts")
    return sha256("|".join(part.strip().casefold() for part in parts).encode("utf-8")).hexdigest()
