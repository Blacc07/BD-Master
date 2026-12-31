"""GeckoTerminal public new/trending pool discovery for the priority chains.

Pool visibility is a research signal, not proof of issuer ownership or buyer intent.
The public API is beta and rate-limited; callers must keep requests bounded.
"""
from __future__ import annotations

from datetime import datetime, timezone
import time
from urllib.parse import quote
from bd_master.sources.contract_and_dex_research import _TTLJsonCache, _read_json, ResearchSourceUnavailable


GECKOTERMINAL_BASE = "https://api.geckoterminal.com/api/v2"
NETWORKS = {
    "eip155:1": "eth",
    "solana": "solana",
    "eip155:56": "bsc",
    "eip155:8453": "base",
    "eip155:42161": "arbitrum",
    "eip155:137": "polygon_pos",
    "tron": "tron",
    "eip155:43114": "avax",
    "ton": "ton",
    "sui": "sui",
    "aptos": "aptos",
    "eip155:10": "optimism",
}
# Hyperliquid has native perp-market data, but is not represented as a
# GeckoTerminal DEX pool network in this adapter.
PAGE_SIZE = 20


def _token_address(relationship: dict | None) -> str | None:
    if not isinstance(relationship, dict):
        return None
    data = relationship.get("data")
    if not isinstance(data, dict):
        return None
    identifier = data.get("id")
    if not isinstance(identifier, str) or "_" not in identifier:
        return None
    network, address = identifier.split("_", 1)
    if not network or not address:
        return None
    return address


class GeckoTerminalPoolDiscovery:
    """Discover new and trending pools using bounded, public GET requests."""

    provider_id = "geckoterminal"

    def __init__(self, fetch_json=_read_json, *, cache_ttl_seconds: int = 60,
                 min_interval_seconds: float = 6.1, sleeper=time.sleep):
        if isinstance(min_interval_seconds, bool) or not isinstance(min_interval_seconds, (int, float)) or not 6 <= min_interval_seconds <= 60:
            raise ValueError("min_interval_seconds must be between 6 and 60")
        self._cache = _TTLJsonCache(fetch_json, ttl_seconds=cache_ttl_seconds, max_entries=128)
        self._min_interval_seconds = float(min_interval_seconds)
        self._sleeper = sleeper

    def discover(self, network_ids: list[str], *, include_trending: bool = True,
                 max_networks: int = 3) -> dict:
        if not isinstance(network_ids, list) or not network_ids:
            raise ValueError("network_ids must be a non-empty list")
        if isinstance(max_networks, bool) or not isinstance(max_networks, int) or not 1 <= max_networks <= 3:
            raise ValueError("max_networks must be between 1 and 3")
        # Validate all inputs before making any network call.
        if any(network_id not in NETWORKS for network_id in network_ids):
            raise ValueError("GeckoTerminal supports only the 12 configured priority networks; Hyperliquid uses its native adapter")
        selected = sorted(set(network_ids))
        if len(selected) > max_networks:
            raise ValueError(f"request covers {len(selected)} networks; max_networks is {max_networks}")
        endpoint_kinds = ["new_pools"]
        if include_trending:
            endpoint_kinds.append("trending_pools")
        records: dict[tuple[str, str], dict] = {}
        sources: list[dict] = []
        for network_id in selected:
            network = NETWORKS[network_id]
            for kind in endpoint_kinds:
                url = f"{GECKOTERMINAL_BASE}/networks/{quote(network, safe='')}/{kind}?page=1"
                if sources:
                    self._sleeper(self._min_interval_seconds)
                payload, retrieved_at = self._cache.fetch_with_metadata(url)
                if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                    raise ResearchSourceUnavailable(f"Unexpected GeckoTerminal {kind} response")
                sources.append({"network_id": network_id, "kind": kind, "url": url,
                                "retrieved_at": retrieved_at})
                for item in payload["data"][:PAGE_SIZE]:
                    if not isinstance(item, dict):
                        continue
                    attrs = item.get("attributes")
                    if not isinstance(attrs, dict):
                        continue
                    pool_address = attrs.get("address")
                    if not isinstance(pool_address, str) or not pool_address.strip():
                        continue
                    relationships = item.get("relationships")
                    relationships = relationships if isinstance(relationships, dict) else {}
                    base_token = _token_address(relationships.get("base_token"))
                    quote_token = _token_address(relationships.get("quote_token"))
                    key = (network_id, pool_address)
                    row = records.setdefault(key, {
                        "network_id": network_id,
                        "provider_network": network,
                        "pool_address": pool_address,
                        "pool_name": str(attrs.get("name") or "")[:240],
                        "base_token_address": base_token,
                        "quote_token_address": quote_token,
                        "pool_created_at": attrs.get("pool_created_at"),
                        "reserve_in_usd": attrs.get("reserve_in_usd"),
                        "volume_usd_24h": (attrs.get("volume_usd") or {}).get("h24")
                            if isinstance(attrs.get("volume_usd"), dict) else None,
                        "base_token_price_usd": attrs.get("base_token_price_usd"),
                        "quote_token_price_usd": attrs.get("quote_token_price_usd"),
                        "discovery_signals": [],
                        "signal_sources": [],
                        "commercial_buying_intent": False,
                        "qualification_status": "REVIEW_REQUIRED",
                        "interpretation": "NEW_OR_TRENDING_DEX_POOL_VISIBILITY_ONLY",
                    })
                    if kind not in row["discovery_signals"]:
                        row["discovery_signals"].append(kind)
                    row["signal_sources"].append({
                        "provider": self.provider_id, "url": url,
                        "retrieved_at": retrieved_at,
                    })
        return {
            "provider": self.provider_id,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "network_ids": selected,
            "source_requests": len(sources),
            "sources": sources,
            "candidate_count": len(records),
            "candidates": list(records.values()),
            "coverage_status": "PARTIALLY_SUPPORTED",
            "warning": (
                "GeckoTerminal public API is beta and approximately 10 calls/minute. "
                "This adapter requests at most 6 network/endpoint combinations per invocation "
                "and is further bounded by max_networks. New/trending pools are not an "
                "exhaustive token directory and do not establish issuer identity, market-making "
                "need, project legitimacy, or ability to pay. Verify token contracts and "
                "official project ownership independently."
            ),
        }
