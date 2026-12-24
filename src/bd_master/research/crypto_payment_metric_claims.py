"""Extract explicit numeric crypto-payment claims from first-party pages.

All output is an unreviewed candidate with exact source excerpts. No claim is
converted into a verified metric, current activity assertion, or qualification score.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from datetime import datetime


_CONTEXT = re.compile(
    r"\b(?:merchant|merchants|business|businesses|payment|payments|"
    r"transaction|transactions|settlement|settlements|payout|payouts|"
    r"processed|processing|checkout|volume)\b",
    re.IGNORECASE,
)
_MONEY = re.compile(
    r"(?P<currency>US\$|USD|EUR|GBP|[$€£])\s*"
    r"(?P<amount>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<scale>trillion|billion|million|thousand|tn|bn|mm|m|k)?",
    re.IGNORECASE,
)
_COUNT = re.compile(
    r"(?P<amount>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>merchants?|businesses|transactions?|payments?|countries|markets)",
    re.IGNORECASE,
)
_NON_PAYMENT_FINANCIAL_CONTEXT = re.compile(
    r"\\b(?:raised|fundrais(?:e|ing)|series\\s+[a-z]|valuation|investment|invested|"
    r"revenue|annual\\s+recurring\\s+revenue|arr|runway|profit|market\\s+cap)\\b",
    re.IGNORECASE,
)
_PERIOD = re.compile(
    r"\\b(?:Q[1-4]\\s+20\\d{2}|FY\\s?20\\d{2}|20\\d{2}|"
    r"last\\s+(?:month|quarter|year)|this\\s+(?:month|quarter|year)|"
    r"per\\s+(?:day|week|month|quarter|year)|monthly|quarterly|annually|"
    r"since\\s+(?:launch|inception))\\b", re.IGNORECASE,
)
_SCALE = {
    None: Decimal("1"), "k": Decimal("1000"), "thousand": Decimal("1000"),
    "m": Decimal("1000000"), "mm": Decimal("1000000"),
    "million": Decimal("1000000"), "bn": Decimal("1000000000"),
    "billion": Decimal("1000000000"), "tn": Decimal("1000000000000"),
    "trillion": Decimal("1000000000000"),
}
_CURRENCY = {"$": "USD", "US$": "USD", "USD": "USD",
             "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP"}


def _number(raw: str, scale: str | None = None) -> str:
    try:
        value = Decimal(raw.replace(",", "")) * _SCALE[scale.lower() if scale else None]
    except (InvalidOperation, KeyError) as exc:
        raise ValueError("Numeric claim cannot be normalized safely") from exc
    if not value.is_finite() or value < 0:
        raise ValueError("Numeric claim must be finite and non-negative")
    return format(value.normalize(), "f")


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """Return a conservative sentence span without splitting decimal numbers."""
    left = max(text.rfind(mark, 0, start) for mark in (".", "!", "?", "\\n")) + 1
    candidates = [position for mark in (".", "!", "?", "\\n")
                  if (position := text.find(mark, end)) >= 0]
    right = min(candidates) if candidates else len(text)
    return left, right


def _excerpt(text: str, start: int, end: int) -> str:
    left, right = _sentence_bounds(text, start, end)
    return " ".join(text[left:right].split())


def extract_crypto_payment_metric_claims(observation: dict, *,
                                         official_website: str,
                                         max_claims: int = 30) -> dict:
    """Extract explicit money/count claims only when nearby payment context exists."""
    from urllib.parse import urlparse

    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object")
    source = observation.get("source_url")
    official = urlparse(official_website)
    parsed = urlparse(source) if isinstance(source, str) else None
    try:
        standard_ports = (
            official.port in (None, 443) and parsed is not None
            and parsed.port in (None, 443)
        )
    except ValueError:
        standard_ports = False
    if (official.scheme != "https" or not official.hostname or official.username
            or official.password or not parsed or parsed.scheme != "https"
            or not parsed.hostname or parsed.username or parsed.password or not standard_ports):
        raise ValueError("Official and source URLs must be standard-port HTTPS")
    official_host = official.hostname.lower().removeprefix("www.")
    source_host = parsed.hostname.lower().removeprefix("www.")
    if source_host != official_host and not source_host.endswith("." + official_host):
        raise ValueError("Metric claim source must belong to recorded official website")
    if observation.get("status") != "UNREVIEWED" or observation.get("qualification_effect") not in (None, "NONE"):
        raise ValueError("Only unreviewed, non-qualifying first-party observations are accepted")
    if observation.get("purpose") not in {"company", "product", "institutional"}:
        raise ValueError("Metric claims require a company, product, or institutional page")
    title, text, retrieved = (observation.get("page_title"),
                              observation.get("extracted_text"),
                              observation.get("retrieved_at"))
    if not isinstance(title, str) or not title.strip() or not isinstance(text, str) or not text.strip():
        raise ValueError("Page title and extracted text are required")
    try:
        observed = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Retrieval timestamp must be ISO-8601") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("Retrieval timestamp must include timezone")
    if not isinstance(max_claims, int) or isinstance(max_claims, bool) or not 1 <= max_claims <= 100:
        raise ValueError("max_claims must be an integer from 1 to 100")

    claims, seen = [], set()
    for pattern, kind in ((_MONEY, "PAYMENT_VALUE_CLAIM"), (_COUNT, "PAYMENT_ACTIVITY_COUNT_CLAIM")):
        for match in pattern.finditer(text):
            start, end = match.span()
            sentence_start, sentence_end = _sentence_bounds(text, start, end)
            context = text[sentence_start:sentence_end]
            if not _CONTEXT.search(context):
                continue
            # A nearby fundraising/revenue figure is not a payment-volume metric.
            nearby = text[max(sentence_start, start - 65):min(sentence_end, end + 65)]
            if _NON_PAYMENT_FINANCIAL_CONTEXT.search(nearby):
                continue
            if kind == "PAYMENT_VALUE_CLAIM":
                currency = _CURRENCY[match.group("currency").upper() if match.group("currency").isalpha()
                                      else match.group("currency")]
                value = _number(match.group("amount"), match.group("scale"))
                unit = currency
            else:
                currency = None
                value = _number(match.group("amount"))
                unit = match.group("unit").lower()
            key = (kind, start, end, value, unit)
            if key in seen:
                continue
            seen.add(key)
            claims.append({
                "claim_type": kind,
                "raw_value_text": match.group(0),
                "normalized_numeric_value": value,
                "unit": unit,
                "currency": currency,
                "excerpt": _excerpt(text, start, end),
                "character_start": start,
                "character_end": end,
                "source_url": source,
                "observed_at": observed.isoformat(),
                "reporting_period_text": next((item.group(0) for item in _PERIOD.finditer(context)), None),
                "reporting_period_status": "EXPLICIT" if _PERIOD.search(context) else "NOT_STATED",
                "claim_status": "UNREVIEWED_FIRST_PARTY_CLAIM",
                "qualification_usable": False,
                "interpretation": "Company-published claim; period, scope, customer attribution and independent verification require review.",
            })
            if len(claims) >= max_claims:
                break
        if len(claims) >= max_claims:
            break

    return {
        "record_type": "CRYPTO_PAYMENT_METRIC_CLAIM_CANDIDATES",
        "source_url": source,
        "page_title": title,
        "retrieved_at": observed.isoformat(),
        "claim_count": len(claims),
        "claims": claims,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": [
            "These are company-published claims, not independently verified facts.",
            "A numeric claim may describe a historical, cumulative, projected, third-party, or unrelated figure.",
            "No reporting period, currency conversion, annualization, current run-rate, or company attribution is inferred.",
            "Marketing claims cannot satisfy qualification metrics until reviewed and independently corroborated.",
        ],
    }
