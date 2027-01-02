"""DEX Screener bridge into BD Master's provider-neutral observation store.

Requires an exact, already-attributed chain slug and token address. Discovery
signals are not ownership evidence; this adapter never qualifies a company.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal
from datetime import datetime, timedelta
from urllib.parse import urlparse

from bd_master.research.market_data import MarketObservation
from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs


# Explicit allowlist for the 13 initial networks. Slugs are provider identifiers,
# not assertions that every chain has equivalent data coverage.
NETWORK_ID_ALIASES = {
    "eth": "eip155:1", "ether": "eip155:1", "ethereum": "eip155:1",
    "bnb": "eip155:56", "binance-smart-chain": "eip155:56", "bsc": "eip155:56",
    "base": "eip155:8453",
    "arb": "eip155:42161", "arbitrum": "eip155:42161",
    "matic": "eip155:137", "polygon-pos": "eip155:137", "polygon": "eip155:137",
    "avax": "eip155:43114", "avalanche": "eip155:43114",
    "optimism": "eip155:10",
}


def canonical_network_id(network_id: str) -> str:
    """Map discovery-provider chain slugs to the repository's canonical network IDs."""
    if not isinstance(network_id, str) or not network_id.strip():
        raise ValueError("network_id is required")
    normalized = network_id.strip().casefold()
    return NETWORK_ID_ALIASES.get(normalized, network_id.strip())


CHAIN_SLUGS = {
    "eip155:1": "ethereum",
    "solana": "solana",
    "eip155:56": "bsc",
    "eip155:8453": "base",
    "eip155:42161": "arbitrum",
    "eip155:137": "polygon",
    "tron": "tron",
    "eip155:43114": "avalanche",
    "ton": "ton",
    "sui": "sui",
    "aptos": "aptos",
    "eip155:10": "optimism",
    "hyperliquid": "hyperliquid",
}


_EVM_ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
_SOLANA_MINT = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_TRON_ADDRESS = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
_MOVE_TYPE = re.compile(r"^0x[0-9a-fA-F]{1,64}::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*$")
_MOVE_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{1,64}$")


def _validate_asset_identifier(network_id: str, asset_identifier: str) -> None:
    """Reject malformed identifiers before querying a provider with an exact asset."""
    if not isinstance(asset_identifier, str) or not asset_identifier.strip():
        raise ValueError("asset_identifier is required")
    if network_id.startswith("eip155:"):
        valid = bool(_EVM_ADDRESS.fullmatch(asset_identifier))
    elif network_id == "solana":
        valid = bool(_SOLANA_MINT.fullmatch(asset_identifier))
    elif network_id == "tron":
        valid = bool(_TRON_ADDRESS.fullmatch(asset_identifier))
    elif network_id == "sui":
        valid = bool(_MOVE_TYPE.fullmatch(asset_identifier))
    elif network_id == "aptos":
        # Aptos supports both legacy Move Coin type tags and modern Fungible
        # Asset Metadata object addresses as distinct exact identifiers.
        valid = bool(_MOVE_TYPE.fullmatch(asset_identifier)
                     or _MOVE_ADDRESS.fullmatch(asset_identifier))
    else:
        # TON and Hyperliquid use provider-specific asset identifiers; require
        # a bounded non-empty string and leave canonicalization to their adapters.
        valid = 1 <= len(asset_identifier) <= 128
    if not valid:
        raise ValueError(f"asset_identifier is malformed for network {network_id}")


def _safe_public_link(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    parsed = urlparse(value)
    try:
        safe_port = parsed.port in (None, 443)
    except ValueError:
        return None
    if (
        parsed.scheme != "https" or not parsed.hostname
        or parsed.username or parsed.password or not safe_port
    ):
        return None
    return value[:2_000]


def _pair_project_links(pair: dict) -> list[dict]:
    """Extract public website/social links from the exact token pair's metadata."""
    result, seen = [], set()

    def add(kind: object, *, url: object = None, handle: object = None) -> None:
        link_type = kind.strip().casefold() if isinstance(kind, str) else ""
        safe_url = _safe_public_link(url)
        safe_handle = handle.strip()[:150] if isinstance(handle, str) and handle.strip() else None
        if not link_type or (safe_url is None and safe_handle is None):
            return
        key = (link_type, safe_url or safe_handle)
        if key in seen:
            return
        seen.add(key)
        result.append({
            "type": link_type,
            "url": safe_url,
            "handle": safe_handle,
            "source_type": "DEXSCREENER_TOKEN_PAIR_METADATA",
            "review_status": "UNREVIEWED",
        })

    for item in pair.get("links") or []:
        if isinstance(item, dict):
            add(item.get("type") or item.get("label"), url=item.get("url"), handle=item.get("handle"))
    info = pair.get("info")
    if isinstance(info, dict):
        for website in info.get("websites") or []:
            if isinstance(website, dict):
                add("website", url=website.get("url"))
        for social in info.get("socials") or []:
            if isinstance(social, dict):
                add(
                    social.get("platform") or social.get("type"),
                    url=social.get("url"),
                    handle=social.get("handle"),
                )
    return result[:30]


class DexScreenerMarketDataProvider:
    """Implement MarketDataProvider for exact-token DEX pair snapshots."""

    provider_id = "dexscreener"

    def __init__(self, pair_source: DexScreenerTokenPairs | None = None):
        self._pair_source = pair_source or DexScreenerTokenPairs()
        self.link_metadata_by_asset: dict[tuple[str, str], dict] = {}

    def fetch_observations(self, network_id: str,
                           asset_identifier: str) -> list[MarketObservation]:
        chain_slug = CHAIN_SLUGS.get(network_id)
        if chain_slug is None:
            raise ValueError(f"network is not in the initial DEX allowlist: {network_id}")
        _validate_asset_identifier(network_id, asset_identifier)
        result = self._pair_source.fetch_pairs(chain_slug, asset_identifier)
        if not isinstance(result, dict):
            raise ValueError("DEX Screener source returned a malformed result")
        observed_at = result.get("observed_at")
        source_url = result.get("source_url")
        pairs = result.get("pairs")
        if not isinstance(observed_at, str) or not observed_at.strip():
            raise ValueError("DEX Screener result is missing its observation timestamp")
        try:
            timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("DEX Screener observation timestamp must be ISO-8601") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("DEX Screener observation timestamp must include a timezone")
        if not isinstance(source_url, str):
            raise ValueError("DEX Screener result is missing a secure source URL")
        parsed_url = urlparse(source_url)
        if (parsed_url.scheme != "https" or parsed_url.hostname != "api.dexscreener.com"
                or parsed_url.username or parsed_url.password
                or parsed_url.port not in (None, 443)):
            raise ValueError("DEX Screener source URL must use the official HTTPS API host without credentials")
        if not isinstance(pairs, list):
            raise ValueError("DEX Screener result pairs must be a list")
        observations = []
        metrics = (
            ("price_usd", "dex_price_usd", "USD"),
            ("liquidity_usd", "dex_pool_liquidity_usd", "USD"),
            ("volume_24h_usd", "dex_volume_24h_usd", "USD/24h"),
            ("buys_24h", "dex_buys_24h", "transactions/24h"),
            ("sells_24h", "dex_sells_24h", "transactions/24h"),
        )
        for pair in pairs:
            if not isinstance(pair, dict) or pair.get("chain_id") != chain_slug:
                continue
            base_token = pair.get("base_token")
            quote_token = pair.get("quote_token")
            if not isinstance(base_token, dict) or not isinstance(quote_token, dict):
                continue
            if network_id.startswith("eip155:"):
                requested = asset_identifier.lower()
                token_addresses = {
                    str(base_token.get("address", "")).lower(),
                    str(quote_token.get("address", "")).lower(),
                }
            else:
                # Solana keys and non-EVM asset identifiers are case-sensitive.
                requested = asset_identifier
                token_addresses = {
                    str(base_token.get("address", "")),
                    str(quote_token.get("address", "")),
                }
            if requested not in token_addresses:
                continue
            pair_address = pair.get("pair_address")
            dex_id = pair.get("dex_id")
            if not isinstance(pair_address, str) or not pair_address.strip():
                continue
            if not isinstance(dex_id, str) or not dex_id.strip():
                continue
            venue_id = f"dex:{dex_id}:{pair_address}"
            base_token = pair.get("base_token") or {}
            base_address = base_token.get("address") if isinstance(base_token, dict) else None
            base_matches_exact_asset = (
                isinstance(base_address, str)
                and (
                    base_address.casefold() == asset_identifier.casefold()
                    if network_id.startswith("eip155:")
                    else base_address == asset_identifier
                )
            )
            links = _pair_project_links(pair) if base_matches_exact_asset else []
            if links:
                metadata_key = (network_id, asset_identifier)
                existing_metadata = self.link_metadata_by_asset.setdefault(
                    metadata_key, {"source_url": source_url, "links": []},
                )
                known_links = {
                    (item.get("type"), item.get("url") or item.get("handle"))
                    for item in existing_metadata["links"]
                }
                for link in links:
                    key = (link.get("type"), link.get("url") or link.get("handle"))
                    if key not in known_links:
                        existing_metadata["links"].append({
                            **link, "source_url": source_url,
                        })
                        known_links.add(key)
            for field, metric, unit in metrics:
                value = pair.get(field)
                if value is not None:
                    if (isinstance(value, bool) or not isinstance(value, (int, float, Decimal))
                            or not (value.is_finite() if isinstance(value, Decimal) else math.isfinite(value))
                            or value < 0):
                        raise ValueError(f"DEX Screener returned an invalid non-negative metric: {field}")
                    if field in {"buys_24h", "sells_24h"} and not isinstance(value, int):
                        raise ValueError(f"DEX Screener transaction count must be an integer: {field}")
                measurement_end = timestamp.isoformat()
                measurement_start = (
                    (timestamp - timedelta(hours=24)).isoformat()
                    if unit.endswith("/24h") else measurement_end
                )
                observations.append(MarketObservation(
                    network_id=network_id,
                    asset_identifier=asset_identifier,
                    venue_id=venue_id,
                    metric_name=metric,
                    value=value,
                    unit=unit,
                    period_start=measurement_start,
                    period_end=measurement_end,
                    provider_id=self.provider_id,
                    source_url=source_url,
                    retrieved_at=observed_at,
                    verification_status="UNVERIFIED" if value is not None else "UNAVAILABLE",
                    methodology=(
                        "DEX Screener pair-level public snapshot; exact requested token "
                        "address matched against base or quote token; provider-reported value."
                    ),
                ))
        return observations
