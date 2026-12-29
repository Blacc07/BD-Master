"""Priority-chain routing for the existing read-only DEX Screener adapter.

This is deliberately token-address driven. It does not claim on-chain indexing,
asset discovery, Hyperliquid perpetual data, or issuer attribution.
"""
from __future__ import annotations

from bd_master.research.chain_registry import get_chain
from bd_master.sources.contract_and_dex_research import (
    DexScreenerTokenDiscovery,
    DexScreenerTokenPairs,
)


# Provider's chain slug is distinct from CAIP/network IDs and display names.
# These are routing identifiers only; an empty provider response is not proof
# that an asset or market does not exist.
PRIORITY_CHAIN_SLUGS = {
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


class PriorityChainDexResearch:
    """Fetch exact-token DEX pairs on the 13 initial priority networks."""

    provider_id = "dexscreener"

    def __init__(self, adapter: DexScreenerTokenPairs | None = None):
        self.adapter = adapter or DexScreenerTokenPairs()

    @staticmethod
    def provider_slug(network_id: str) -> str:
        if network_id not in PRIORITY_CHAIN_SLUGS:
            raise ValueError("network is outside the initial 13-chain priority scope")
        chain = get_chain(network_id)
        if chain is None:
            raise ValueError("unknown network identifier")
        if chain.integration_status != "PARTIALLY_SUPPORTED":
            raise ValueError("network is not enabled for priority DEX research")
        return PRIORITY_CHAIN_SLUGS[network_id]

    def discover_candidates(self, network_ids: list[str], *, include_boosts: bool = True) -> dict:
        if not isinstance(network_ids, list) or not network_ids:
            raise ValueError("network_ids must be a non-empty explicit priority list")
        # Validate the entire request before any outbound call.
        slugs = sorted({self.provider_slug(network_id) for network_id in network_ids})
        discovery = DexScreenerTokenDiscovery(
            fetch_json=getattr(self.adapter, "_fetch_json", None) or __import__(
                "bd_master.sources.contract_and_dex_research", fromlist=["_read_json"]
            )._read_json
        )
        result = discovery.discover(slugs, include_boosts=include_boosts)
        result["network_ids"] = sorted(set(network_ids))
        result["coverage_status"] = "PARTIALLY_SUPPORTED"
        result["coverage_scope"] = "latest public token profiles and promotion feeds only"
        return result

    def fetch_token_pairs(self, network_id: str, token_identifier: str) -> dict:
        slug = self.provider_slug(network_id)
        result = self.adapter.fetch_pairs(slug, token_identifier)
        result["network_id"] = network_id
        result["coverage_status"] = "PARTIALLY_SUPPORTED"
        result["coverage_scope"] = (
            "DEX pair observations for supplied exact token identifier only"
        )
        result["not_covered"] = [
            "automatic token discovery",
            "on-chain transactions and active addresses",
            "CEX order books and cross-exchange comparisons",
            "issuer ownership or company attribution",
            "historical 7-day/30-day observations unless independently collected",
        ]
        if network_id == "hyperliquid":
            result["not_covered"].append(
                "Hyperliquid native perpetual order book, funding, open interest and liquidations"
            )
        return result
