"""Evidence-first classification of public buying-intent and commercial trigger signals.

Research triage only: never verifies the speaker, proves open procurement, changes
qualification, or initiates outreach. Source and date provenance are retained.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
import re

ACTIVE_WINDOW = timedelta(days=90)
SERVICE_TERMS = {
    "market_making": r"\b(?:market[ -]?making|market maker|liquidity provider|liquidity management)\b",
    "hft": r"\b(?:high[- ]frequency|low[- ]latency|execution infrastructure|algorithmic trading infrastructure)\b",
    "cex_dex_liquidity": r"\b(?:CEX|DEX|exchange|pool|order[- ]book|liquidity (?:pool|depth|distribution))\b",
    "crypto_payment_integration": r"\b(?:crypto payments?|stablecoin payments?|payment gateway|payment processor|merchant settlement|payment infrastructure)\b",
}
PROCUREMENT = re.compile(r"\b(?:RFQ|RFP|request for (?:proposal|quotation|quote)|tender|seeking|looking for|inviting proposals|evaluating providers|selecting a provider|procurement)\b", re.I)
REPLACEMENT = re.compile(r"\b(?:replace|replacing|replacement|switch(?:ing)? provider|dissatisfied|underperform(?:ing|ance)|terminate(?:d|s)? (?:our )?(?:market maker|provider))\b", re.I)
NEED = re.compile(r"\b(?:need|needs|require|requires|want|wants|seeking|looking for|request(?:ing|ed)?)\b", re.I)
TRIGGER = re.compile(r"\b(?:TGE|token generation event|token launch|exchange listing|listing date|token unlock|vesting unlock|funding round|raised (?:\$|USD|\d)|mainnet launch|mainnet migration)\b", re.I)
CLOSED = re.compile(r"\b(?:closed|expired|completed|cancelled|canceled|withdrawn|no longer seeking|position filled|selected a provider|engagement ended|were seeking|was seeking|previously sought|had requested)\b", re.I)


def _timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def classify_buying_intent(observation, *, as_of=None, active_window=ACTIVE_WINDOW):
    """Classify one public observation without granting qualification effect."""
    if not isinstance(observation, dict):
        raise ValueError("observation must be an object")
    for field in ("source_url", "source_name", "excerpt", "source_type"):
        if not isinstance(observation.get(field), str) or not observation[field].strip():
            raise ValueError(f"{field} is required")
    url = urlparse(observation["source_url"])
    try:
        standard_port = url.port in (None, 443)
    except ValueError:
        standard_port = False
    if url.scheme != "https" or not url.hostname or url.username or url.password or not standard_port:
        raise ValueError("source_url must be a credential-free standard-port HTTPS URL")
    published_raw = observation.get("published_at")
    published = _timestamp(published_raw, "published_at") if published_raw is not None else None
    retrieved = _timestamp(observation.get("retrieved_at"), "retrieved_at")
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if ((published is not None and published > retrieved + timedelta(minutes=5))
            or retrieved > now + timedelta(minutes=5)):
        raise ValueError("observation timestamps are inconsistent or in the future")
    if not isinstance(active_window, timedelta) or active_window <= timedelta(0):
        raise ValueError("active_window must be a positive timedelta")

    excerpt = " ".join(observation["excerpt"].split())
    detected = [name for name, pattern in SERVICE_TERMS.items() if re.search(pattern, excerpt, re.I)]
    supplied = observation.get("service")
    if supplied:
        if supplied not in SERVICE_TERMS:
            raise ValueError("unsupported service identifier")
        if supplied not in detected:
            detected.append(supplied)
    if supplied in detected:
        service = supplied
    elif "market_making" in detected and re.search(
        r"\b(?:market[ -]?maker|market[ -]?making|liquidity provider)\b", excerpt, re.I,
    ):
        service = "market_making"
    elif "cex_dex_liquidity" in detected:
        service = "cex_dex_liquidity"
    elif "market_making" in detected:
        service = "market_making"
    else:
        service = detected[0] if len(detected) == 1 else None
    age = now - published if published is not None else None
    procurement, replacement, need, trigger = (
        bool(PROCUREMENT.search(excerpt)), bool(REPLACEMENT.search(excerpt)),
        bool(NEED.search(excerpt)), bool(TRIGGER.search(excerpt)),
    )
    stale = age > active_window if age is not None else False
    closed = bool(CLOSED.search(excerpt))
    if (stale or closed) and (procurement or replacement or need):
        classification = "HISTORICAL_NEED"
    elif stale or closed:
        classification = "NO_DEMONSTRATED_NEED"
    elif published is None and (procurement or replacement or need):
        classification = "UNDATED_NEEDS_REVIEW"
    elif service and replacement:
        classification = "PROVIDER_REPLACEMENT"
    elif service and procurement:
        classification = "ACTIVE_PROCUREMENT"
    elif service and need:
        classification = "EXPLICIT_NEED"
    elif trigger:
        classification = "STRONG_TRIGGER"
    elif service:
        classification = "INFERRED_NEED"
    else:
        classification = "NO_DEMONSTRATED_NEED"

    return {
        "record_type": "PUBLIC_BUYING_INTENT_SIGNAL_CANDIDATE",
        "classification": classification,
        "service": service,
        "detected_services": detected,
        "published_at": published.isoformat() if published is not None else None,
        "publication_date_status": "KNOWN" if published is not None else "UNKNOWN",
        "retrieved_at": retrieved.isoformat(),
        "age_days": round(max(0.0, age.total_seconds()) / 86400, 2) if age is not None else None,
        "source_name": observation["source_name"].strip(),
        "source_url": observation["source_url"],
        "source_type": observation["source_type"].strip(),
        "evidence_excerpt": excerpt,
        "review_status": "UNREVIEWED",
        "verification_required": [
            "verify_source_author_and_project_attribution",
            "verify_exact_request_and_service_scope",
            "verify_procurement_is_still_open",
        ],
        "qualification_effect": "NONE",
        "outreach_authorized": False,
        "limitations": [
            "Text classification is a research triage hypothesis, not verified buyer intent.",
            "A TGE, listing, funding or unlock trigger is not procurement evidence.",
            "No private competitor scoring algorithm or undisclosed threshold is reproduced.",
        ],
    }
