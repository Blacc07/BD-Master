"""Evidence-first classification of public buying-intent and commercial trigger signals.

Research triage only: source and date provenance are retained. Classification
does not verify the speaker, project attribution, open procurement, or authority.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
import re


SERVICE_TERMS = {
    "market_making": r"\b(?:market[ -]?making|market maker|liquidity provider)\b",
    "hft": r"\b(?:high[- ]frequency trading|HFT|low[- ]latency execution|execution infrastructure|algorithmic trading infrastructure)\b",
    "cex_dex_liquidity": r"\b(?:CEX/DEX liquidity|CEX liquidity|DEX liquidity|liquidity pool|order[- ]book liquidity|liquidity depth|liquidity distribution|liquidity management)\b",
    "crypto_payment_integration": r"\b(?:(?:crypto|stablecoin|digital asset) (?:payments?|payment gateway|payment processor|payment infrastructure|payouts?)|merchant crypto settlement|crypto payment integration)\b",
}
PROCUREMENT = re.compile(
    r"\b(?:RFQ|RFP|request for (?:proposal|quotation|quote)|tender|inviting proposals|"
    r"evaluating providers|selecting a provider|seeking|looking for)\b", re.I,
)
REPLACEMENT = re.compile(
    r"\b(?:replace|replacing|replacement|switch(?:ing)? provider|dissatisfied|"
    r"underperform(?:ing|ance)|terminate(?:d|s)? (?:our )?(?:market maker|provider))\b", re.I,
)
NEED = re.compile(r"\b(?:need|needs|require|requires|want|wants|request(?:ing|ed)?)\b", re.I)
TRIGGER = re.compile(
    r"\b(?:TGE|token generation event|exchange listing|listing date|token unlock|"
    r"vesting unlock|funding round|raised (?:\$|USD|\d))\b", re.I,
)
MARKET_WEAKNESS = re.compile(
    r"\b(?:thin|weak|shallow|low|limited|poor|fragmented|insufficient|inconsistent)\b"
    r"[^.!?]{0,70}\b(?:liquidity|order[- ]book|depth)\b|"
    r"\b(?:liquidity|order[- ]book|depth)\b[^.!?]{0,70}"
    r"\b(?:thin|weak|shallow|low|limited|poor|fragmented|insufficient|inconsistent)\b|"
    r"\b(?:wide|widening|poor|excessive|high|elevated)\b[^.!?]{0,70}\b(?:spreads?|slippage)\b|"
    r"\b(?:spreads?|slippage)\b[^.!?]{0,70}"
    r"\b(?:wide|widening|poor|excessive|high|elevated)\b|"
    r"\b(?:poor|weak|slow|high[- ]latency|excessive latency)\b[^.!?]{0,70}\b(?:execution|latency)\b|"
    r"\b(?:execution|latency)\b[^.!?]{0,70}\b(?:poor|weak|slow|high[- ]latency|excessive)\b",
    re.I,
)
CLOSED = re.compile(
    r"\b(?:closed|expired|cancelled|canceled|withdrawn|no longer seeking|"
    r"position filled|selected a provider|engagement ended|were seeking|was seeking|"
    r"previously sought|had requested)\b", re.I,
)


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


def classify_buying_intent(observation, *, as_of=None):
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
    if ((published is not None and published > retrieved)
            or retrieved > now):
        raise ValueError("observation timestamps are inconsistent or in the future")

    excerpt = " ".join(observation["excerpt"].split())
    detected = [
        name for name, pattern in SERVICE_TERMS.items()
        if re.search(pattern, excerpt, re.I)
    ]
    supplied = observation.get("service")
    if supplied:
        if supplied not in SERVICE_TERMS:
            raise ValueError("unsupported service identifier")
        if supplied not in detected:
            raise ValueError("service must be supported by the source excerpt")
    if supplied in detected:
        service = supplied
    elif "market_making" in detected and re.search(
        r"\b(?:market[ -]?maker|market[ -]?making)\b", excerpt, re.I,
    ):
        service = "market_making"
    elif "cex_dex_liquidity" in detected and re.search(
        r"\b(?:CEX|DEX|order[- ]book|liquidity pool|liquidity depth|liquidity distribution)\b",
        excerpt, re.I,
    ):
        service = "cex_dex_liquidity"
    elif "market_making" in detected:
        service = "market_making"
    else:
        service = detected[0] if len(detected) == 1 else None

    service_pattern = SERVICE_TERMS.get(service) if service else None
    service_spans = [
        match.span() for match in re.finditer(service_pattern, excerpt, re.I)
    ] if service_pattern else []

    def related_to_service(pattern, *, max_gap=24, same_sentence=False, exclude_closed=False):
        if not service_spans:
            return False
        for match in pattern.finditer(excerpt):
            sentence_start = max(excerpt.rfind(".", 0, match.start()), excerpt.rfind("!", 0, match.start()), excerpt.rfind("?", 0, match.start())) + 1
            sentence_ends = [position for position in (excerpt.find(".", match.end()), excerpt.find("!", match.end()), excerpt.find("?", match.end())) if position >= 0]
            sentence_end = min(sentence_ends) if sentence_ends else len(excerpt)
            if exclude_closed and CLOSED.search(excerpt[sentence_start:sentence_end]):
                continue
            if any(
                max(0, max(match.start(), start) - min(match.end(), end)) <= max_gap
                and not (same_sentence and re.search(
                    r"[.!?]", excerpt[min(match.end(), end):max(match.start(), start)]
                ))
                for start, end in service_spans
            ):
                return True
        return False

    # Procurement verbs (RFQ/RFP/tender/provider selection) may frame a full
    # sentence; generic seeking/need/replacement language must directly name
    # the service to avoid treating unrelated hiring as procurement.
    strong_procurement = re.compile(
        r"\b(?:RFQ|RFP|request for (?:proposal|quotation|quote)|tender|"
        r"inviting proposals|evaluating providers|selecting a provider)\b", re.I,
    )
    generic_procurement = re.compile(r"\b(?:seeking|looking for)\b", re.I)
    procurement = related_to_service(strong_procurement, max_gap=200, same_sentence=True, exclude_closed=True) or related_to_service(generic_procurement, same_sentence=True, exclude_closed=True)
    replacement = related_to_service(REPLACEMENT, same_sentence=True, exclude_closed=True)
    need = related_to_service(NEED, same_sentence=True, exclude_closed=True)
    trigger = related_to_service(TRIGGER, max_gap=200, same_sentence=True)
    closed = related_to_service(CLOSED, max_gap=40, same_sentence=True)
    historical_action = re.compile(
        r"\b(?:previously sought|had requested|were seeking|was seeking|"
        r"no longer seeking|position filled|selected a provider)\b", re.I,
    )
    historical_request = closed and (
        related_to_service(strong_procurement, max_gap=200, same_sentence=True)
        or related_to_service(generic_procurement, same_sentence=True)
        or related_to_service(REPLACEMENT, same_sentence=True)
        or related_to_service(NEED, same_sentence=True)
        or related_to_service(historical_action, max_gap=40, same_sentence=True)
    )
    market_weakness = related_to_service(MARKET_WEAKNESS, max_gap=200, same_sentence=True)

    if service and historical_request and not (procurement or replacement or need):
        classification = "HISTORICAL_NEED"
    elif service and replacement:
        classification = "PROVIDER_REPLACEMENT"
    elif service and procurement:
        classification = "ACTIVE_PROCUREMENT"
    elif service and need:
        classification = "EXPLICIT_NEED"
    elif service and trigger:
        classification = "STRONG_TRIGGER"
    elif service and market_weakness:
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
    }


def classify_discovery_signal(signal: dict, *, as_of: datetime | None = None) -> dict:
    """Classify an RSS/public-web discovery item without treating snippets as verified truth."""
    if not isinstance(signal, dict):
        # The existing public-web discovery pipeline emits a typed DiscoverySignal.
        # Normalize its documented fields without changing the source record.
        required = ("article_url", "title", "summary", "source_name", "published_at", "observed_at")
        if not all(hasattr(signal, name) for name in required):
            raise ValueError("discovery signal must be an object or a supported discovery record")
        signal = {
            "article_url": signal.article_url,
            "title": signal.title,
            "summary": signal.summary,
            "source_name": signal.source_name,
            "publisher": signal.publisher,
            "published_at": signal.published_at,
            "observed_at": signal.observed_at,
        }
    source_url = signal.get("article_url") or signal.get("source_url")
    title = signal.get("title")
    summary = signal.get("summary") or signal.get("snippet") or ""
    if not isinstance(title, str) or not title.strip() or not isinstance(summary, str):
        raise ValueError("discovery signal requires a title and text summary")
    published_raw = signal.get("published_at")
    published = None
    if published_raw is not None:
        if not isinstance(published_raw, str) or not published_raw.strip():
            raise ValueError("Discovery publication date must be a parseable timezone-aware date")
        try:
            parsed_published = datetime.fromisoformat(published_raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed_published = parsedate_to_datetime(published_raw)
            except (TypeError, ValueError, OverflowError):
                raise ValueError("Discovery publication date is not parseable") from None
        if parsed_published.tzinfo is None or parsed_published.utcoffset() is None:
            raise ValueError("Discovery publication date must include a timezone")
        published = parsed_published.astimezone(timezone.utc).isoformat()
    retrieved_raw = signal.get("observed_at") or signal.get("retrieved_at")
    if isinstance(retrieved_raw, datetime):
        if retrieved_raw.tzinfo is None or retrieved_raw.utcoffset() is None:
            raise ValueError("discovery retrieval timestamp must include a timezone")
        retrieved = retrieved_raw.isoformat()
    elif isinstance(retrieved_raw, str):
        retrieved = retrieved_raw
    else:
        raise ValueError("discovery signal requires its actual retrieval timestamp")
    source_name = signal.get("publisher") or signal.get("source_name")
    if not isinstance(source_name, str) or not source_name.strip():
        try:
            source_name = urlparse(source_url).hostname
        except (TypeError, ValueError):
            source_name = None
    if not isinstance(source_name, str) or not source_name.strip():
        raise ValueError("Discovery signal requires a source name or source hostname")
    source_name = source_name.strip()[:200]
    try:
        parsed_source = urlparse(source_url)
        source_port = parsed_source.port
    except (TypeError, ValueError):
        parsed_source, source_port = None, None
    if (parsed_source is None or parsed_source.scheme != "https"
            or not parsed_source.hostname or parsed_source.username
            or parsed_source.password or source_port not in (None, 443)):
        return {
            "classification": None,
            "source_status": "REJECTED",
            "source_url": source_url,
            "source_type": "PUBLIC_RSS_OR_WEB_DISCOVERY",
            "reason": "Buying-intent assessment requires a credential-free standard-port HTTPS source.",
            "review_status": "UNREVIEWED",
            "qualification_effect": "NONE",
            "outreach_authorized": False,
        }
    source_host = parsed_source.hostname.lower().removeprefix("www.")
    if source_host in {"x.com", "twitter.com"} or source_host.endswith(".x.com"):
        source_type = "PUBLIC_X_POST_OR_PROFILE"
    elif source_host in {"t.me", "telegram.me"} or source_host.endswith(".t.me"):
        source_type = "PUBLIC_TELEGRAM_CHANNEL_OR_PROFILE"
    else:
        source_type = "PUBLIC_RSS_OR_WEB_DISCOVERY"
    return classify_buying_intent({
        "source_url": source_url,
        "source_name": source_name,
        "source_type": source_type,
        "excerpt": (title.strip() + " " + summary.strip())[:4000],
        "published_at": published,
        "retrieved_at": retrieved,
    }, as_of=as_of)
