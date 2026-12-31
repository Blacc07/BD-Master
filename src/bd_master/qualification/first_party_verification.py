"""Conservative verification of first-party claims for BD Master.

This verifies source attribution, recorded-company identity, freshness, and the
presence of explicit pipeline-specific wording. It does not verify the truth of
a company's marketing claims, infer commercial capacity, or invent metric scores.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse


MAX_OBSERVATION_AGE = timedelta(days=90)
FUTURE_CLOCK_SKEW = timedelta(minutes=5)
SOURCE_RELIABILITY = 0.75

_PATTERNS = {
    "market_making_hft": {
        "market_making_or_hft_activity": (
            r"\bmarket[ -]making\b",
            r"\bmarket[ -]maker\b",
            r"\bliquidity provider\b",
            r"\bprovide(?:s|d|ing)? liquidity\b",
            r"\bliquidity provision\b",
            r"\b(?:CEX|DEX)(?:\s*(?:/|and)\s*(?:CEX|DEX))? liquidity management\b",
            r"\b(?:centralized|decentralized)(?:\s+and\s+(?:centralized|decentralized))? exchange liquidity management\b",
            r"\bhigh[ -]frequency trading\b",
            r"\bHFT (?:trading|strategies|systems|infrastructure|firm)\b",
            r"\blow[ -]latency trading\b",
            r"\bquantitative trading\b",
            r"\balgorithmic trading\b",
            r"\bproprietary trading\b",
        ),
        "market_making_activity": (
            r"\bmarket[ -]making\b",
            r"\bmarket[ -]maker\b",
            r"\bliquidity provider\b",
            r"\bprovide(?:s|d|ing)? liquidity\b",
            r"\bliquidity provision\b",
        ),
        "cex_dex_liquidity_management": (
            r"\b(?:CEX|DEX)(?:\s*(?:/|and)\s*(?:CEX|DEX))? liquidity management\b",
            r"\b(?:centralized|decentralized)(?:\s+and\s+(?:centralized|decentralized))? exchange liquidity management\b",
            r"\bliquidity management (?:for|across) (?:CEX|DEX|centralized|decentralized) exchanges?\b",
            r"\b(?:CEX|DEX) market depth management\b",
        ),
        "hft_activity": (
            r"\bhigh[ -]frequency trading\b",
            r"\bHFT\b",
            r"\blow[ -]latency trading\b",
        ),
        "institutional_or_professional_presence": (
            r"\binstitutional (?:clients?|trading|liquidity)\b",
            r"\bprofessional (?:trading|clients?|counterparties)\b",
            r"\bserv(?:e|es|ing) (?:institutional|professional) clients?\b",
        ),
        "market_quality_need": (
            r"\bmarket quality\b",
            r"\bmarket depth\b",
            r"\b(?:tight|wide) spreads\b",
            r"\border book depth\b",
            r"\bslippage\b",
            r"\bliquidity gaps?\b",
            r"\blow liquidity\b",
            r"\bthin liquidity\b",
            r"\bthin order books?\b",
            r"\bshallow order books?\b",
            r"\bwide bid[ -]ask spreads?\b",
            r"\bfragmented liquidity\b",
            r"\blow order[ -]book depth\b",
        ),
        "buying_signals": (
            r"\bseeking (?:market makers?|liquidity providers?|liquidity partners?)\b",
            r"\blooking for (?:market makers?|liquidity providers?|liquidity partners?)\b",
            r"\bmarket[ -]making partner(?:ship)?\b",
            r"\bliquidity partner(?:ship)?\b",
            r"\blaunching new (?:markets|trading pairs)\b",
            r"\bexpanding (?:markets|trading pairs)\b",
            r"\b(?:hiring|recruiting) (?:quantitative researchers?|low[ -]latency engineers?|execution traders?|systematic traders?)\b",
            r"\b(?:seeking|looking for) (?:HFT|high[ -]frequency trading|algorithmic trading) (?:technology|infrastructure|partners?)\b",
            r"\bexpanding (?:into )?(?:digital asset|crypto) trading\b",
            r"\btoken generation event\b",
            r"\bTGE\b",
            r"\btoken launch\b",
            r"\bexchange listing\b",
            r"\bnew trading pair\b",
        ),
        "external_buying_mandate": (
            r"\b(?:request for proposal|RFP|request for tender|tender)\b.{0,120}\b(?:market[ -]making|market[ -]maker|liquidity|HFT|high[ -]frequency|execution)\b",
            r"\b(?:market[ -]making|liquidity management|HFT|execution) (?:RFP|tender|request for proposal)\b",
            r"\b(?:seeking|looking for|selecting|appointing|procuring|invites? proposals from|inviting proposals from)\b.{0,100}\b(?:(?:external|third[ -]party|independent)\s+)?(?:market[ -]makers?|market[ -]making (?:providers?|firms?)|liquidity (?:providers?|managers?|partners?)|HFT providers?|high[ -]frequency trading providers?|execution providers?)\b",
        ),
        "commercial_capacity": (
            r"\braised\s+(?:USD\s*)?\$?\s*[0-9]",
            r"\bseries [a-f]\b",
            r"\bfunded by\b",
            r"\bbacked by\b",
            r"\bassets under management\b",
            r"\bannual revenue\b",
            r"\brevenue\b",
            r"\bprofitable\b",
            r"\b(?:monthly )?trading volume\b",
        ),
    },
    "crypto_payments": {
        "crypto_payment_product_or_infrastructure": (
            r"\bcrypto payment (?:gateway|processing|processor|infrastructure)\b",
            r"\bcryptocurrency payment processing\b",
            r"\bprocess(?:es|ing)? crypto payments?\b",
            r"\bstablecoin payment rails?\b",
            r"\bmerchant settlement\b",
            r"\bbusiness payouts?\b",
            r"\bpayment API\b",
        ),
        "crypto_payment_integration_intent": (
            r"\b(?:plan(?:s|ning)?|intend(?:s|ing)?|aim(?:s|ing)?|seek(?:s|ing)?|looking|preparing)\s+to\s+(?:integrate|add|support|accept)\s+(?:crypto|cryptocurrency|stablecoin) payments?\b",
            r"\b(?:announced|announcing)\s+(?:plans|an intention)\s+to\s+(?:integrate|add|support|accept)\s+(?:crypto|cryptocurrency|stablecoin) payments?\b",
            r"\b(?:crypto|stablecoin) payment integration (?:is )?(?:planned|on our roadmap|coming soon)\b",
        ),
        "business_customer_or_merchant_focus": (
            r"\bmerchants?\b",
            r"\bbusiness customers?\b",
            r"\benterprise customers?\b",
            r"\bB2B payments?\b",
            r"\bsupplier payouts?\b",
        ),
        "operational_business": (
            r"\bserving (?:businesses|merchants|enterprise customers)\b",
            r"\btrusted by (?:businesses|merchants|enterprises)\b",
            r"\bcurrently (?:process|processing) payments?\b",
            r"\bavailable to (?:businesses|merchants)\b",
        ),
        "external_buying_mandate": (
            r"\b(?:RFP|request for proposal|request for tender|tender|vendor selection)\b.{0,120}\b(?:crypto|cryptocurrency|stablecoin|digital asset) payment (?:processor|processing|gateway|infrastructure|integration)\b",
            r"\b(?:crypto|cryptocurrency|stablecoin|digital asset) payment (?:processor|processing|gateway|infrastructure|integration) (?:RFP|tender|request for proposal)\b",
            r"\b(?:seeking|looking for|selecting|appointing|procuring|inviting proposals from)\b.{0,100}\b(?:(?:external|third[ -]party)\s+)?(?:crypto|cryptocurrency|stablecoin|digital asset) payment (?:providers?|processors?|gateways?|infrastructure|integration partners?)\b",
        ),
        "commercial_capacity": (
            r"\braised\s+(?:USD\s*)?\$?\s*[0-9]",
            r"\bseries [a-f]\b",
            r"\bfunded by\b",
            r"\bbacked by\b",
            r"\bprocessed?\s+(?:USD\s*)?\$?\s*[0-9]",
            r"\bpayment volume\b",
            r"\bmonthly revenue\b",
            r"\brevenue\b",
            r"\blicensed\b",
            r"\bregulated\b",
        ),
    },
}

_NEGATION = re.compile(
    r"\b(?:not|never|does not|do not|doesn't|don't|no longer|ceased|stopped)\b"
    r"(?:\W+\w+){0,5}\W*$",
    re.IGNORECASE,
)


def _host(url: str) -> str:
    parsed = urlparse(url)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError("Source must be a credential-free standard-port HTTPS URL")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("retrieved_at must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("retrieved_at must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("retrieved_at must be timezone-aware and include a timezone")
    return parsed.astimezone(timezone.utc)


def _contains_company_name(company_name: str, text: str) -> bool:
    name = " ".join(company_name.casefold().split())
    normalized = " ".join(text.casefold().split())
    if not name or len(name) < 3:
        return False
    return re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", normalized) is not None


def _find_claims(text: str, pipeline: str) -> list[dict]:
    claims = []
    for claim, patterns in _PATTERNS[pipeline].items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                prefix = text[max(0, match.start() - 100):match.start()]
                if _NEGATION.search(prefix):
                    continue
                left, right = max(0, match.start() - 180), min(len(text), match.end() + 180)
                excerpt = " ".join(text[left:right].split())
                claims.append({
                    "claim": claim,
                    "matched_phrase": match.group(0),
                    "excerpt": excerpt,
                })
                break
            if any(item["claim"] == claim for item in claims):
                break
    return claims


def verify_first_party_page(
    company: dict,
    observation: dict,
    pipeline: str,
    *,
    as_of: datetime | None = None,
) -> dict:
    """Verify first-party attribution and explicit claims without inventing metrics."""
    if pipeline not in _PATTERNS:
        raise ValueError("Unsupported pipeline")
    if not isinstance(company, dict) or not isinstance(observation, dict):
        raise ValueError("company and observation must be objects")
    company_name = company.get("name")
    website = company.get("website")
    if not isinstance(company_name, str) or not company_name.strip():
        raise ValueError("Recorded company name is required")
    official_host = _host(website) if isinstance(website, str) else ""
    source_url = observation.get("source_url")
    source_host = _host(source_url) if isinstance(source_url, str) else ""
    if source_host != official_host and not source_host.endswith("." + official_host):
        raise ValueError("Observation is not hosted on the recorded official domain")

    title = observation.get("page_title")
    page_text = observation.get("text", observation.get("extracted_text"))
    if not isinstance(title, str) or not isinstance(page_text, str) or not page_text.strip():
        raise ValueError("Observation must contain a title and non-empty page text")
    retrieved = _timestamp(observation.get("retrieved_at", ""))
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if retrieved > now + FUTURE_CLOCK_SKEW:
        raise ValueError("Observation timestamp is materially in the future")
    if now - retrieved > MAX_OBSERVATION_AGE:
        return {
            "status": "STALE",
            "company_id": company.get("company_id"),
            "pipeline": pipeline,
            "source_url": source_url,
            "retrieved_at": retrieved.isoformat(),
            "verified_claims": [],
            "commercial_metrics": {},
            "qualification_usable": False,
            "reason": "OBSERVATION_EXCEEDS_90_DAY_LIMIT",
        }

    combined = title + " " + page_text
    identity_match = _contains_company_name(company_name, title) or _contains_company_name(company_name, page_text)
    if not identity_match:
        return {
            "status": "IDENTITY_NOT_ESTABLISHED",
            "company_id": company.get("company_id"),
            "pipeline": pipeline,
            "source_url": source_url,
            "retrieved_at": retrieved.isoformat(),
            "verified_claims": [],
            "commercial_metrics": {},
            "qualification_usable": False,
            "reason": "EXACT_RECORDED_COMPANY_NAME_NOT_FOUND_ON_OFFICIAL_PAGE",
        }

    # Company names/page titles are identity evidence, not proof of commercial activity.
    claims = _find_claims(page_text, pipeline)
    if pipeline == "market_making_hft":
        # Only accept an explicit first-party Binance symbol declaration. Random
        # uppercase tickers or mentions of Binance are not attribution evidence.
        symbol_pattern = re.compile(
            r"\b(?:(?:our|the company'?s)\s+)?Binance\s+"
            r"(?:spot\s+)?(?:trading\s+)?symbol\s*(?:is|:)\s*"
            r"([A-Z0-9]{5,20})\b"
        )
        symbol_match = symbol_pattern.search(combined)
        if symbol_match and not _NEGATION.search(combined[max(0, symbol_match.start() - 100):symbol_match.start()]):
            claims.append({
                "claim": "company_exchange_symbol_attribution",
                "matched_phrase": symbol_match.group(0),
                "excerpt": " ".join(combined[max(0, symbol_match.start() - 180):min(len(combined), symbol_match.end() + 180)].split()),
                "exchange": "Binance",
                "symbol": symbol_match.group(1),
            })
    identity_evidence = {
        "claim": "company_identity_and_first_party_presence",
        "source_name": "Recorded company first-party website",
        "source_url": source_url,
        "observed_at": retrieved.isoformat(),
        "excerpt": title.strip() or company_name,
        "source_reliability": SOURCE_RELIABILITY,
        "verification_basis": "Exact recorded company name on recorded official HTTPS domain",
    }
    verified = [identity_evidence]
    for item in claims:
        verified.append({
            "claim": item["claim"],
            "source_name": "Recorded company first-party website",
            "source_url": source_url,
            "observed_at": retrieved.isoformat(),
            "excerpt": item["excerpt"],
            "source_reliability": SOURCE_RELIABILITY,
            "verification_basis": "Explicit non-negated first-party wording; claim remains a company disclosure",
            **({"exchange": item["exchange"], "symbol": item["symbol"]}
               if item.get("claim") == "company_exchange_symbol_attribution" else {}),
        })

    return {
        "status": "SOURCE_AND_IDENTITY_VERIFIED",
        "company_id": company.get("company_id"),
        "pipeline": pipeline,
        "source_url": source_url,
        "retrieved_at": retrieved.isoformat(),
        "verified_claims": verified,
        "commercial_metrics": {},
        "qualification_usable": False,
        "limitations": [
            "Verifies attribution and explicit wording, not the truth of the company's claims.",
            "One first-party domain is one source group; it is not independent corroboration.",
            "Commercial capacity and numeric opportunity metrics are never inferred.",
            "No decision, score, hard-gate status, or submission is changed.",
        ],
    }
