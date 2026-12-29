"""DEX Screener bridge into BD Master's provider-neutral observation store.

Requires an exact, already-attributed chain slug and token address. Discovery
signals are not ownership evidence; this adapter never qualifies a company.
"""
from __future__ import annotations

from bd_master.research.market_data import MarketObservation
from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs


# Explicit allowlist for the 13 initial networks. Slugs are provider identifiers,
# not assertions that every chain has equivalent data coverage.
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


class DexScreenerMarketDataProvider:
    """Implement MarketDataProvider for exact-token DEX pair snapshots."""

    provider_id = "dexscreener"

    def __init__(self, pair_source: DexScreenerTokenPairs | None = None):
        self._pair_source = pair_source or DexScreenerTokenPairs()

    def fetch_observations(self, network_id: str,
                           asset_identifier: str) -> list[MarketObservation]:
        chain_slug = CHAIN_SLUGS.get(network_id)
        if chain_slug is None:
            raise ValueError(f"network is not in the initial DEX allowlist: {network_id}")
        result = self._pair_source.fetch_pairs(chain_slug, asset_identifier)
        observed_at = result["observed_at"]
        source_url = result["source_url"]
        observations = []
        metrics = (
            ("price_usd", "dex_price_usd", "USD"),
            ("liquidity_usd", "dex_pool_liquidity_usd", "USD"),
            ("volume_24h_usd", "dex_volume_24h_usd", "USD/24h"),
            ("buys_24h", "dex_buys_24h", "transactions/24h"),
            ("sells_24h", "dex_sells_24h", "transactions/24h"),
        )
        for pair in result["pairs"]:
            pair_address = pair.get("pair_address")
            dex_id = pair.get("dex_id")
            if not isinstance(pair_address, str) or not pair_address.strip():
                continue
            if not isinstance(dex_id, str) or not dex_id.strip():
                continue
            venue_id = f"dex:{dex_id}:{pair_address}"
            for field, metric, unit in metrics:
                value = pair.get(field)
                observations.append(MarketObservation(
                    network_id=network_id,
                    asset_identifier=asset_identifier,
                    venue_id=venue_id,
                    metric_name=metric,
                    value=value,
                    unit=unit,
                    period_start=None,
                    period_end=observed_at,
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
