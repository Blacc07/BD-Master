"""Priority-chain routing for the existing read-only DEX Screener adapter.

This is deliberately token-address driven. It does not claim on-chain indexing,
asset discovery, Hyperliquid perpetual data, or issuer attribution.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bd_master.research.chain_registry import get_chain
from bd_master.research.market_data import MarketObservation, compare_cross_venue_observations
from bd_master.research.cex_observations import normalize_spot_snapshot
from bd_master.sources.hyperliquid_research import HyperliquidPerpetualMarkets
from bd_master.sources.evm_rpc_research import EVMTokenContractResearch
from bd_master.sources.solana_rpc_research import SolanaTokenResearch
from bd_master.sources.sui_rpc_research import SuiCoinResearch
from bd_master.sources.aptos_rest_research import AptosCoinResearch
from bd_master.sources.ton_rpc_research import TONAccountResearch
from bd_master.sources.tron_rpc_research import TRONAccountResearch
from bd_master.sources.kraken_market_data import KrakenSpotMarketDataAdapter
from bd_master.sources.coinbase_market_data import CoinbaseExchangeMarketDataAdapter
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

    def __init__(self, adapter: DexScreenerTokenPairs | None = None, discovery_adapter: DexScreenerTokenDiscovery | None = None, hyperliquid_adapter: HyperliquidPerpetualMarkets | None = None, evm_adapter: EVMTokenContractResearch | None = None, solana_adapter: SolanaTokenResearch | None = None, sui_adapter: SuiCoinResearch | None = None, aptos_adapter: AptosCoinResearch | None = None, ton_adapter: TONAccountResearch | None = None, tron_adapter: TRONAccountResearch | None = None, kraken_adapter: KrakenSpotMarketDataAdapter | None = None, coinbase_adapter: CoinbaseExchangeMarketDataAdapter | None = None):
        self.adapter = adapter or DexScreenerTokenPairs()
        self.discovery_adapter = discovery_adapter or DexScreenerTokenDiscovery()
        self.hyperliquid_adapter = hyperliquid_adapter or HyperliquidPerpetualMarkets()
        self.evm_adapter = evm_adapter or EVMTokenContractResearch()
        self.solana_adapter = solana_adapter or SolanaTokenResearch()
        self.sui_adapter = sui_adapter or SuiCoinResearch()
        self.aptos_adapter = aptos_adapter or AptosCoinResearch()
        self.ton_adapter = ton_adapter or TONAccountResearch()
        self.tron_adapter = tron_adapter or TRONAccountResearch()
        self.kraken_adapter = kraken_adapter or KrakenSpotMarketDataAdapter()
        self.coinbase_adapter = coinbase_adapter or CoinbaseExchangeMarketDataAdapter()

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
        result = self.discovery_adapter.discover(slugs, include_boosts=include_boosts)
        result["network_ids"] = sorted(set(network_ids))
        result["coverage_status"] = "PARTIALLY_SUPPORTED"
        result["coverage_scope"] = "latest public token profiles and promotion feeds only"
        return result

    def fetch_evm_token_observations(self, network_id: str, token_address: str) -> list[MarketObservation]:
        """Fetch chain-verified contract observations on configured EVM networks."""
        self.provider_slug(network_id)
        if not network_id.startswith("eip155:"):
            raise ValueError("EVM contract adapter requires an EVM network")
        return self.evm_adapter.fetch_token_observations(network_id, token_address)

    def compare_cex_observations(self, observations: list[MarketObservation], *, tolerance_fraction: float = 0.01) -> dict:
        """Compare exact-asset CEX observations across venues without discarding conflicts."""
        return compare_cross_venue_observations(observations, tolerance_fraction)

    def fetch_coinbase_observations(self, product_id: str, *, network_id: str, base_asset: str, quote_currency: str) -> list[MarketObservation]:
        snapshot = self.fetch_coinbase_spot_snapshot(product_id)
        return normalize_spot_snapshot(snapshot, network_id=network_id, exchange_id="coinbase", asset_identifier=base_asset, quote_currency=quote_currency)

    def fetch_kraken_observations(self, pair: str, *, network_id: str, base_asset: str, quote_currency: str, depth: int = 100) -> list[MarketObservation]:
        snapshot = self.fetch_kraken_spot_snapshot(pair, depth=depth)
        return normalize_spot_snapshot(snapshot, network_id=network_id, exchange_id="kraken", asset_identifier=base_asset, quote_currency=quote_currency)

    def fetch_coinbase_spot_snapshot(self, product_id: str) -> dict:
        """Fetch an exact Coinbase Exchange product as an independent CEX data point."""
        return self.coinbase_adapter.fetch_snapshot(product_id)

    def fetch_kraken_spot_snapshot(self, pair: str, depth: int = 100) -> dict:
        """Fetch an exact Kraken spot pair as an independent CEX data point."""
        return self.kraken_adapter.fetch_snapshot(pair, depth=depth)

    def fetch_tron_account_observations(self, address: str) -> list[MarketObservation]:
        """Fetch TRON block height and native TRX balance via read-only node."""
        self.provider_slug("tron")
        return self.tron_adapter.fetch_account_observations(address)

    def fetch_ton_account_observations(self, address: str) -> list[MarketObservation]:
        """Fetch TON masterchain and exact account balance via read-only API."""
        self.provider_slug("ton")
        return self.ton_adapter.fetch_account_observations(address)

    def fetch_aptos_fungible_asset_observations(self, metadata_address: str) -> list[MarketObservation]:
        """Fetch modern Aptos Fungible Asset metadata by exact metadata object address."""
        self.provider_slug("aptos")
        return self.aptos_adapter.fetch_fungible_asset_observations(metadata_address)

    def fetch_aptos_coin_observations(self, coin_type: str) -> list[MarketObservation]:
        """Fetch Aptos legacy CoinInfo metadata via read-only REST."""
        self.provider_slug("aptos")
        return self.aptos_adapter.fetch_coin_observations(coin_type)

    def fetch_sui_coin_observations(self, coin_type: str) -> list[MarketObservation]:
        """Fetch native Sui coin metadata and supply via public read-only RPC."""
        self.provider_slug("sui")
        return self.sui_adapter.fetch_coin_observations(coin_type)

    def fetch_solana_token_observations(self, mint_address: str) -> list[MarketObservation]:
        """Fetch finalized native Solana mint observations via public RPC."""
        self.provider_slug("solana")
        return self.solana_adapter.fetch_token_observations(mint_address)

    def fetch_hyperliquid_perpetual_observations(self, coin: str) -> list[MarketObservation]:
        """Use Hyperliquid native perp data, not a DEX pool proxy."""
        return self.hyperliquid_adapter.fetch_observations(coin)

    def fetch_market_observations(self, network_id: str, token_identifier: str) -> list[MarketObservation]:
        """Return source-attributed observations without converting missing data to zero."""
        result = self.fetch_token_pairs(network_id, token_identifier)
        retrieved_at = result["observed_at"]
        observed = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        start_24h = (observed - timedelta(hours=24)).isoformat()
        observations = []
        metric_fields = (
            ("liquidity_usd", "dex_pool_liquidity_usd", "USD", None, None),
            ("volume_24h_usd", "dex_volume_24h_usd", "USD", start_24h, retrieved_at),
            ("buys_24h", "dex_buys_24h", "transactions", start_24h, retrieved_at),
            ("sells_24h", "dex_sells_24h", "transactions", start_24h, retrieved_at),
            ("price_usd", "dex_price_usd", "USD_per_token", None, None),
        )
        for pair in result["pairs"]:
            venue = f'{pair.get("dex_id") or "unknown-dex"}:{pair.get("pair_address") or "unknown-pair"}'
            source_url = pair.get("pair_url") or result["source_url"]
            for field, metric, unit, period_start, period_end in metric_fields:
                value = pair.get(field)
                if value is None:
                    continue
                try:
                    numeric = float(value)
                except (TypeError, ValueError):
                    continue
                observations.append(MarketObservation(
                    network_id=network_id,
                    asset_identifier=token_identifier,
                    venue_id=venue,
                    metric_name=metric,
                    value=numeric,
                    unit=unit,
                    period_start=period_start,
                    period_end=period_end,
                    provider_id=self.provider_id,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    verification_status="UNVERIFIED",
                    methodology="DEX Screener pair-level response; exact chain and base/quote token identity matched; provider-reported value.",
                ))
        return observations

    def persist_dex_market_observations(self, repository, network_id: str,
                                        token_identifier: str) -> list[int]:
        """Append exact-token DEX observations to the evidence store.

        Empty provider results remain empty and never become zero-valued
        observations. Persistence does not promote or qualify the token.
        """
        if repository is None or not callable(
            getattr(repository, "save_market_observations", None)
        ):
            raise ValueError("repository must support save_market_observations")
        observations = self.fetch_market_observations(network_id, token_identifier)
        if not observations:
            return []
        return repository.save_market_observations(observations)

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


    def discover_geckoterminal_pools(
        self, network_ids: list[str], *, include_trending: bool = True,
        max_networks: int = 3,
    ) -> dict:
        """Discover new/trending DEX pools; never qualifies a token or issuer."""
        from bd_master.sources.geckoterminal_pool_discovery import GeckoTerminalPoolDiscovery

        adapter = GeckoTerminalPoolDiscovery()
        return adapter.discover(
            network_ids, include_trending=include_trending,
            max_networks=max_networks,
        )


    def research_discovered_candidates(
        self, network_ids: list[str], *, include_boosts: bool = True,
        max_candidates: int = 20,
    ) -> dict:
        """Join public token discovery to exact-address DEX market research.

        Output is a review queue, not qualified prospects. Company/issuer
        ownership and commercial eligibility require separate first-party evidence.
        """
        if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 50:
            raise ValueError("max_candidates must be between 1 and 50")
        discovered = self.discover_candidates(network_ids, include_boosts=include_boosts)
        candidates = discovered.get("candidates")
        if not isinstance(candidates, list):
            raise ValueError("Discovery adapter returned an invalid candidate list")
        researched = []
        source_failures = []
        for candidate in candidates[:max_candidates]:
            if not isinstance(candidate, dict):
                continue
            chain_slug = candidate.get("chain_id")
            token_address = candidate.get("token_address")
            if not isinstance(chain_slug, str) or not isinstance(token_address, str):
                continue
            try:
                market = self.adapter.fetch_pairs(chain_slug, token_address)
            except Exception as exc:
                # A failed provider is an unknown market observation, not zero
                # activity and not a reason to discard the candidate silently.
                market = {
                    "source_name": "DEX Screener token-pairs market data",
                    "chain_id": chain_slug,
                    "token_address": token_address,
                    "pair_count": None,
                    "pairs": [],
                    "source_failure": type(exc).__name__,
                }
                source_failures.append({
                    "chain_id": chain_slug,
                    "token_address": token_address,
                    "error_type": type(exc).__name__,
                })
            pairs = market.get("pairs", [])
            volumes = [p["volume_24h_usd"] for p in pairs if p.get("volume_24h_usd") is not None]
            liquidities = [p["liquidity_usd"] for p in pairs if p.get("liquidity_usd") is not None]
            venues = sorted({p["dex_id"] for p in pairs if isinstance(p.get("dex_id"), str)})
            # Do not sum pool metrics: quote assets, duplicate routing and
            # fragmented pools require normalization before portfolio totals.
            candidate_identity_links = [
                link for link in candidate.get("links", [])
                if isinstance(link, dict) and link.get("url")
            ]
            researched.append({
                "candidate": candidate,
                "market_research": market,
                "market_summary": {
                    "observed_pair_count": len(pairs),
                    "venue_count": len(venues),
                    "venues": venues,
                    "highest_reported_pool_liquidity_usd": max(liquidities) if liquidities else None,
                    "highest_reported_pool_volume_24h_usd": max(volumes) if volumes else None,
                    "market_metrics_status": "OBSERVED" if pairs else (
                        "UNAVAILABLE" if market.get("source_failure") else "NO_MATCHING_PAIRS_RETURNED"
                    ),
                    "aggregation_policy": "Per-pool maxima only; no cross-pool sums or inferred token-wide totals.",
                },
                "identity_research": {
                    "project_name": None,
                    "official_website": None,
                    "candidate_public_links": candidate_identity_links,
                    "status": "UNVERIFIED",
                    "next_required_step": "Verify project identity and token issuer ownership using first-party sources.",
                },
                "commercial_qualification": {
                    "status": "NOT_QUALIFIED",
                    "review_status": "REVIEW_REQUIRED",
                    "qualification_usable": False,
                    "reason": "Token discovery and DEX market data alone do not establish a legitimate issuer, commercial need, ability to pay, or decision-maker.",
                    "missing_requirements": [
                        "verified project and issuer identity",
                        "first-party evidence linking issuer to exact token contract",
                        "independent commercial buying signal or plausible market-making need",
                        "commercial capacity evidence",
                        "relevant public decision-maker",
                    ],
                },
            })
        return {
            "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
            "network_ids": sorted(set(network_ids)),
            "discovery_candidate_count": len(candidates),
            "researched_candidate_count": len(researched),
            "max_candidates": max_candidates,
            "source_failures": source_failures,
            "candidates": researched,
            "qualification_policy": "No automatic qualification from token profiles, boosts, trending ranks, or pool metrics.",
            "truncated": len(candidates) > max_candidates,
        }
