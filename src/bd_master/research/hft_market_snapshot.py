"""Fetch read-only exchange observations only for explicitly attributed company symbols.

An exact exchange symbol must already be present in fresh, reviewed evidence on
the recorded official company domain. The resulting snapshot remains raw,
unreviewed market context and never becomes qualification evidence automatically.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from bd_master.sources.public_market_data import BinanceSpotMarketDataAdapter


SYMBOL_CLAIM = "company_exchange_symbol_attribution"
MAX_ATTRIBUTION_AGE_DAYS = 90


def _same_official_domain(source_url: str, website: str) -> bool:
    source, official = urlparse(source_url), urlparse(website)
    if source.scheme != "https" or official.scheme != "https":
        return False
    if (not source.hostname or not official.hostname or source.username or source.password
            or official.username or official.password):
        return False
    try:
        if source.port not in (None, 443) or official.port not in (None, 443):
            return False
    except ValueError:
        return False
    source_host = source.hostname.lower().removeprefix("www.")
    official_host = official.hostname.lower().removeprefix("www.")
    return source_host == official_host or source_host.endswith("." + official_host)


def _fresh_timestamp(value: str, now: datetime) -> bool:
    try:
        observed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return False
    if observed.tzinfo is None or observed.utcoffset() is None:
        return False
    observed = observed.astimezone(timezone.utc)
    return observed <= now + timedelta(minutes=5) and now - observed <= timedelta(days=MAX_ATTRIBUTION_AGE_DAYS)


def collect_attributed_hft_snapshot(
    repository,
    company_id: str,
    symbol: str,
    *,
    adapter: BinanceSpotMarketDataAdapter | None = None,
    as_of: datetime | None = None,
) -> dict:
    """Collect one exact Binance symbol snapshot after checking fresh official attribution."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("An exact exchange symbol is required")
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)

    company = repository.get_company(company_id)
    matching = []
    for row in repository.list_pipeline_evidence(company_id, "market_making_hft"):
        if row["claim"] != SYMBOL_CLAIM:
            continue
        if not _same_official_domain(row["source_url"], company["website"]):
            continue
        if not _fresh_timestamp(row["observed_at"], now):
            continue
        excerpt = row["excerpt"]
        import re
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(symbol) + r"(?![A-Za-z0-9])", excerpt, re.IGNORECASE):
            matching.append(row)

    if not matching:
        raise ValueError(
            "No fresh official-domain reviewed evidence explicitly attributes this exact symbol to the company"
        )

    snapshot = (adapter or BinanceSpotMarketDataAdapter()).fetch_snapshot(symbol)
    result = {
        "record_type": "ATTRIBUTED_EXCHANGE_MARKET_OBSERVATION",
        "company_id": company_id,
        "company_name": company["name"],
        "pipeline": "market_making_hft",
        "symbol": symbol,
        "symbol_attribution": {
            "claim": SYMBOL_CLAIM,
            "source_url": matching[-1]["source_url"],
            "observed_at": matching[-1]["observed_at"],
            "excerpt": matching[-1]["excerpt"],
            "status": "FRESH_REVIEWED_OFFICIAL_DOMAIN_ATTRIBUTION",
            "qualification_usable": False,
        },
        "market_snapshot": snapshot,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "limitations": [
            "A published symbol attribution is not proof of beneficial ownership or control of the exchange account.",
            "Exchange-level spot activity is not proof of the company's own HFT or market-making activity.",
            "A single 24-hour ticker/order-book snapshot is not a sustained activity time series.",
            "The snapshot is market context only and cannot satisfy hard gates or commercial metrics.",
        ],
    }
    return result
