"""Priority-chain routing for the existing read-only DEX Screener adapter.

This is deliberately token-address driven. It does not claim on-chain indexing,
asset discovery, Hyperliquid perpetual data, or issuer attribution.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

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
        max_networks: int = 3, adapter=None,
    ) -> dict:
        """Discover new/trending DEX pools; never qualifies a token or issuer."""
        if adapter is None:
            from bd_master.sources.geckoterminal_pool_discovery import GeckoTerminalPoolDiscovery
            adapter = GeckoTerminalPoolDiscovery()
        return adapter.discover(
            network_ids, include_trending=include_trending,
            max_networks=max_networks,
        )

    @staticmethod
    def _merge_gecko_pool_candidates(candidates: list[dict], pool_report: dict) -> tuple[list[dict], int]:
        """Merge GeckoTerminal base-token discoveries by chain and exact asset ID."""
        slug_by_network = dict(PRIORITY_CHAIN_SLUGS)
        by_key = {}
        for item in candidates:
            if not isinstance(item, dict):
                continue
            chain, address = item.get("chain_id"), item.get("token_address")
            if isinstance(chain, str) and isinstance(address, str):
                normalized = address.lower() if chain in {
                    "ethereum", "bsc", "base", "arbitrum", "polygon",
                    "avalanche", "optimism",
                } else address
                by_key[(chain, normalized)] = item

        added = 0
        for pool in pool_report.get("candidates", []):
            if not isinstance(pool, dict):
                continue
            chain_slug = slug_by_network.get(pool.get("network_id"))
            address = pool.get("base_token_address")
            if not chain_slug or not isinstance(address, str) or not address.strip():
                continue
            normalized = address.lower() if chain_slug in {
                "ethereum", "bsc", "base", "arbitrum", "polygon",
                "avalanche", "optimism",
            } else address
            key = (chain_slug, normalized)
            observation = {
                "provider": "geckoterminal",
                "network_id": pool.get("network_id"),
                "pool_address": pool.get("pool_address"),
                "pool_name": pool.get("pool_name"),
                "pool_created_at": pool.get("pool_created_at"),
                "reserve_in_usd": pool.get("reserve_in_usd"),
                "volume_usd_24h": pool.get("volume_usd_24h"),
                "discovery_signals": list(pool.get("discovery_signals", [])),
                "signal_sources": list(pool.get("signal_sources", [])),
                "interpretation": "POOL_VISIBILITY_ONLY",
            }
            candidate = by_key.get(key)
            if candidate is None:
                candidate = {
                    "chain_id": chain_slug, "token_address": address,
                    "url": None, "description": pool.get("pool_name"),
                    "links": [], "discovery_signals": [],
                    "signal_sources": {},
                    "discovery_signal_interpretation": "NEW_OR_TRENDING_POOL_VISIBILITY_ONLY",
                            "qualification_status": "REVIEW_REQUIRED",
                    "discovery_providers": ["geckoterminal"],
                }
                candidates.append(candidate)
                by_key[key] = candidate
                added += 1
            providers = candidate.setdefault("discovery_providers", ["dexscreener"])
            if "geckoterminal" not in providers:
                providers.append("geckoterminal")
            pools = candidate.setdefault("geckoterminal_pool_observations", [])
            pool_key = (pool.get("network_id"), pool.get("pool_address"))
            if not any((row.get("network_id"), row.get("pool_address")) == pool_key
                       for row in pools if isinstance(row, dict)):
                pools.append(observation)
            candidate["multi_source_discovery"] = True
        return candidates, added


    @staticmethod
    def _fetch_candidate_market_batch(adapter, candidates: list[dict], *, max_workers: int = 3) -> dict[int, tuple[dict, dict | None]]:
        """Fetch independent exact-token market lookups concurrently, with a hard worker cap.

        Results are returned in candidate-index order regardless of completion order.
        A provider failure is retained per candidate as unavailable evidence; it
        never becomes a zero metric or silently removes the candidate.
        """
        if isinstance(max_workers, bool) or not isinstance(max_workers, int) or not 1 <= max_workers <= 4:
            raise ValueError("max_workers must be between 1 and 4")
        requests = []
        for index, candidate in enumerate(candidates):
            if not isinstance(candidate, dict):
                continue
            chain_slug = candidate.get("chain_id")
            token_address = candidate.get("token_address")
            if isinstance(chain_slug, str) and isinstance(token_address, str):
                requests.append((index, chain_slug, token_address))
        if not requests:
            return {}

        def fetch_one(item):
            index, chain_slug, token_address = item
            try:
                return index, adapter.fetch_pairs(chain_slug, token_address), None
            except Exception as exc:
                return index, {
                    "source_name": "DEX Screener token-pairs market data",
                    "chain_id": chain_slug,
                    "token_address": token_address,
                    "pair_count": None,
                    "pairs": [],
                    "source_failure": type(exc).__name__,
                }, {
                    "chain_id": chain_slug,
                    "token_address": token_address,
                    "error_type": type(exc).__name__,
                }

        results = {}
        with ThreadPoolExecutor(
            max_workers=min(max_workers, len(requests)),
            thread_name_prefix="bdm-market",
        ) as executor:
            # executor.map preserves input order, making output reproducible.
            for index, market, failure in executor.map(fetch_one, requests):
                results[index] = (market, failure)
        return results

    def research_candidate_market_data(
        self, candidates: list[dict], *, max_candidates: int = 20,
    ) -> dict:
        """Fetch exact-address DEX pair metrics for already-discovered token candidates.

        This joins discovery feeds to venue-level market observations without
        re-running token discovery or inferring project/company ownership.
        Only the highest-liquidity individual pool is used for the compact
        market-gap input; pool metrics are never summed.
        """
        if not isinstance(candidates, list):
            raise ValueError("candidates must be a list")
        if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 50:
            raise ValueError("max_candidates must be between 1 and 50")
        supported_slugs = set(PRIORITY_CHAIN_SLUGS.values())
        eligible = []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            chain_id = candidate.get("chain_id")
            provider_slug = PRIORITY_CHAIN_SLUGS.get(chain_id)
            if provider_slug is None and chain_id in supported_slugs:
                provider_slug = chain_id
            if (
                provider_slug is not None
                and isinstance(candidate.get("token_address"), str)
                and candidate.get("token_address").strip()
            ):
                eligible.append((candidate, provider_slug))
        # Round-robin across priority networks so a burst on one chain
        # cannot consume the entire bounded market-research budget.
        by_slug = {}
        for candidate, provider_slug in eligible:
            by_slug.setdefault(provider_slug, []).append((candidate, provider_slug))
        network_order = list(dict.fromkeys(PRIORITY_CHAIN_SLUGS.values()))
        selected = []
        while len(selected) < max_candidates:
            added = False
            for provider_slug in network_order:
                network_candidates = by_slug.get(provider_slug, [])
                if network_candidates:
                    selected.append(network_candidates.pop(0))
                    added = True
                    if len(selected) >= max_candidates:
                        break
            if not added:
                break
        market_inputs = []
        for candidate, provider_slug in selected:
            market_input = dict(candidate)
            market_input["chain_id"] = provider_slug
            market_inputs.append(market_input)
        market_batch = self._fetch_candidate_market_batch(
            self.adapter, market_inputs, max_workers=3,
        )
        researched = []
        source_failures = []
        for index, (candidate, provider_slug) in enumerate(selected):
            market_result = market_batch.get(index)
            if market_result is None:
                market, failure = {}, {
                    "chain_id": candidate.get("chain_id"),
                    "token_address": candidate.get("token_address"),
                    "error_type": "MissingMarketBatchResult",
                }
            else:
                market, failure = market_result
            if failure is not None:
                failure = (
                    dict(failure) if isinstance(failure, dict)
                    else {"error_type": type(failure).__name__}
                )
                failure["chain_id"] = candidate.get("chain_id")
                failure["token_address"] = candidate.get("token_address")
                source_failures.append(failure)
            pairs_value = market.get("pairs", []) if isinstance(market, dict) else []
            pairs = [
                pair for pair in pairs_value
                if isinstance(pair, dict)
            ] if isinstance(pairs_value, list) else []
            primary = max(
                pairs,
                key=lambda pair: (
                    pair.get("liquidity_usd")
                    if isinstance(pair, dict) and pair.get("liquidity_usd") is not None
                    else -1
                ),
                default=None,
            )
            project_links = []
            seen_project_links = set()
            for pair in pairs:
                for link in pair.get("project_links", []) if isinstance(pair.get("project_links"), list) else []:
                    if not isinstance(link, dict):
                        continue
                    link_key = (
                        str(link.get("type") or "").casefold(),
                        str(link.get("url") or link.get("handle") or "").casefold(),
                    )
                    if link_key[1] and link_key not in seen_project_links:
                        seen_project_links.add(link_key)
                        project_links.append(dict(link))
                        if len(project_links) >= 30:
                            break
                if len(project_links) >= 30:
                    break
            primary_summary = None
            if isinstance(primary, dict):
                primary_summary = {
                    "dex_id": primary.get("dex_id"),
                    "pair_address": primary.get("pair_address"),
                    "pair_url": primary.get("pair_url"),
                    "liquidity_usd": primary.get("liquidity_usd"),
                    "volume_24h_usd": primary.get("volume_24h_usd"),
                    "price_usd": primary.get("price_usd"),
                    "buys_24h": primary.get("buys_24h"),
                    "sells_24h": primary.get("sells_24h"),
                }
            researched.append({
                "chain_id": candidate.get("chain_id"),
                "provider_chain_slug": provider_slug,
                "token_address": candidate.get("token_address"),
                "status": (
                    "OBSERVED" if primary_summary is not None
                    else "UNAVAILABLE" if failure is not None
                    else "NO_MATCHING_PAIRS_RETURNED"
                ),
                "observed_at": market.get("observed_at") if isinstance(market, dict) else None,
                "source_url": market.get("source_url") if isinstance(market, dict) else None,
                "pair_count": len(pairs),
                "primary_pair": primary_summary,
                "project_links": project_links,
                "source_failure": failure,
                "qualification_effect": "NONE",
                "aggregation_policy": "Highest-liquidity individual pool only; no cross-pool sums.",
            })
        return {
            "record_type": "DEX_EXACT_ADDRESS_MARKET_RESEARCH",
            "candidate_count": len(candidates),
            "supported_candidate_count": len(eligible),
            "researched_candidate_count": len(researched),
            "skipped_outside_priority_scope": len(candidates) - len(eligible),
            "max_candidates": max_candidates,
            "truncated": len(eligible) > max_candidates,
            "selection_policy": "Round-robin across supported priority networks; preserve discovery order within each network.",
            "source_failures": source_failures,
            "candidates": researched,
            "qualification_effect": "NONE",
        }

    def research_discovered_candidates(
        self, network_ids: list[str], *, include_boosts: bool = True,
        max_candidates: int = 20, include_geckoterminal: bool = False,
        gecko_max_networks: int = 3,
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
        gecko_research = {"status": "NOT_REQUESTED", "candidate_count": 0,
                          "new_token_candidates_added": 0, "qualification_effect": "NONE"}
        if include_geckoterminal:
            from bd_master.sources.geckoterminal_pool_discovery import NETWORKS
            if isinstance(gecko_max_networks, bool) or not isinstance(gecko_max_networks, int) or not 1 <= gecko_max_networks <= 3:
                raise ValueError("gecko_max_networks must be between 1 and 3")
            selected_gecko_networks = [n for n in network_ids if n in NETWORKS][:gecko_max_networks]
            if selected_gecko_networks:
                try:
                    pool_report = self.discover_geckoterminal_pools(
                        selected_gecko_networks, include_trending=True,
                        max_networks=gecko_max_networks,
                    )
                    candidates, added = self._merge_gecko_pool_candidates(candidates, pool_report)
                    # Prioritize candidates independently surfaced by both providers
                    # so a capped research batch does not starve the second source.
                    candidates.sort(key=lambda item: not bool(
                        isinstance(item, dict) and item.get("multi_source_discovery")
                    ))
                    gecko_research = {
                        "status": "FETCHED_REVIEW_ONLY",
                        "network_ids": selected_gecko_networks,
                        "candidate_count": pool_report.get("candidate_count", 0),
                        "new_token_candidates_added": added,
                        "source_requests": pool_report.get("source_requests", 0),
                        "sources": pool_report.get("sources", []),
                        "warning": pool_report.get("warning"),
                        "qualification_effect": "NONE",
                    }
                except Exception as exc:
                    gecko_research = {
                        "status": "UNAVAILABLE", "network_ids": selected_gecko_networks,
                        "error_type": type(exc).__name__, "qualification_effect": "NONE",
                    }
            else:
                gecko_research = {
                    "status": "NOT_APPLICABLE",
                    "reason": "No selected network is mapped to GeckoTerminal pool discovery.",
                    "qualification_effect": "NONE",
                }
        researched = []
        source_failures = []
        # DEX lookups are independent and network-bound. Fetch them in a small,
        # fixed worker pool to reduce wall-clock time without unbounded fan-out.
        market_batch = self._fetch_candidate_market_batch(
            self.adapter, candidates[:max_candidates], max_workers=3,
        )
        # Fetch a bounded sample of configured independent-publication feeds once
        # per research run, then match only explicit candidate identity mentions.
        external_signals = []
        feed_research = {"status": "UNAVAILABLE", "feed_count": 0, "signal_count": 0}
        try:
            from pathlib import Path
            from bd_master.discovery.config import load_feeds
            from bd_master.discovery.rss import RSSDiscoveryAdapter
            from bd_master.models import Pipeline
            from bd_master.research.corroboration import assess_discovery_signal
            configured_feeds = load_feeds(Path("config/sources.toml"))
            selected_feeds = tuple(
                feed for feed in configured_feeds if feed.enabled
            )[:12]
            if selected_feeds:
                external_signals = RSSDiscoveryAdapter(
                    selected_feeds, requests_per_second=0.5,
                    max_attempts=2,
                ).discover()
                feed_research = {
                    "status": "FETCHED_REVIEW_ONLY",
                    "feed_count": len(selected_feeds),
                    "signal_count": len(external_signals),
                    "qualification_effect": "NONE",
                }
        except Exception as exc:
            # Feed/XML/provider failures remain unavailable and never become
            # negative market evidence or abort the token research batch.
            feed_research = {
                "status": "UNAVAILABLE",
                "feed_count": 0,
                "signal_count": 0,
                "error_type": type(exc).__name__,
                "qualification_effect": "NONE",
            }
        for candidate_index, candidate in enumerate(candidates[:max_candidates]):
            if not isinstance(candidate, dict):
                continue
            chain_slug = candidate.get("chain_id")
            token_address = candidate.get("token_address")
            if not isinstance(chain_slug, str) or not isinstance(token_address, str):
                continue
            market_result = market_batch.get(candidate_index)
            if market_result is None:
                continue
            market, failure = market_result
            if failure is not None:
                # A failed provider is an unknown market observation, not zero
                # activity and not a reason to discard the candidate silently.
                source_failures.append(failure)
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
            first_party = self._research_candidate_first_party(candidate)
            official_website = first_party.get("identity_research", {}).get("official_website")
            external_corroboration = []
            if isinstance(official_website, str):
                from urllib.parse import urlparse
                from bd_master.research.corroboration import assess_discovery_signal
                official_domain = (urlparse(official_website).hostname or "").lower().removeprefix("www.")
                identity_terms = [
                    str(candidate.get("name") or "").strip(),
                    str(first_party.get("identity_research", {}).get("project_name") or "").strip(),
                    official_domain,
                ]
                identity_terms = [term.casefold() for term in identity_terms if len(term) >= 4]
                for signal in external_signals:
                    signal_text = f"{signal.title} {signal.summary}".casefold()
                    if not any(term in signal_text for term in identity_terms):
                        continue
                    try:
                        assessed = assess_discovery_signal(
                            {
                                "pipeline": signal.pipeline.value,
                                "signal_id": signal.signal_id,
                                "source_name": signal.source_name,
                                "publisher": signal.publisher,
                                "article_url": signal.article_url,
                                "title": signal.title,
                                "summary": signal.summary,
                                "published_at": signal.published_at,
                                "observed_at": signal.observed_at.isoformat(),
                            },
                            official_website=official_website,
                        )
                    except ValueError:
                        continue
                    assessed["candidate_identity_match"] = "EXPLICIT_NAME_OR_DOMAIN_MENTION"
                    assessed["qualification_effect"] = "NONE"
                    external_corroboration.append(assessed)
            research_record = {
                "candidate": candidate,
                "discovery_provenance": {
                    "providers": candidate.get("discovery_providers", ["dexscreener"]),
                    "geckoterminal_pool_observations": candidate.get("geckoterminal_pool_observations", []),
                    "qualification_effect": "NONE",
                },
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
                    **first_party["identity_research"],
                    "candidate_public_links": candidate_identity_links,
                    "token_issuer_ownership": "UNVERIFIED",
                    "next_required_step": "Independently verify issuer ownership of this exact chain and token contract; first-party website identity candidates are not sufficient.",
                },
                "first_party_research": first_party["first_party_research"],
                "external_corroboration": {
                    "status": "CANDIDATES_FOUND" if external_corroboration else "NO_MATCHING_EXTERNAL_SIGNALS",
                    "candidate_count": len(external_corroboration),
                    "candidates": external_corroboration,
                    "feed_research": feed_research,
                    "qualification_usable": False,
                },
                "commercial_qualification": {
                    "status": "NOT_QUALIFIED",
                    "review_status": "REVIEW_REQUIRED",
                    "qualification_usable": False,
                    "reason": "Token discovery and DEX market data alone do not establish a legitimate issuer, commercial need, ability to pay, or decision-maker.",
                    "missing_requirements": [
                        "verified project and issuer identity",
                        "first-party evidence linking issuer to exact token contract",
                        "independent market-quality evidence or a corroborated service-fit hypothesis",
                        "commercial capacity evidence",
                        "relevant public decision-maker",
                    ],
                },
            }
            from bd_master.research.prospect_dossier import build_prospect_dossier
            research_record["prospect_dossier"] = build_prospect_dossier(research_record)
            researched.append(research_record)
        return {
            "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
            "network_ids": sorted(set(network_ids)),
            "discovery_candidate_count": len(candidates),
            "researched_candidate_count": len(researched),
            "max_candidates": max_candidates,
            "source_failures": source_failures,
            "geckoterminal_research": gecko_research,
            "candidates": researched,
            "qualification_policy": "No automatic qualification from token profiles, boosts, trending ranks, or pool metrics.",
            "truncated": len(candidates) > max_candidates,
        }


    @staticmethod
    def _research_candidate_first_party(candidate: dict) -> dict:
        """Inspect one candidate-provided HTTPS website; never promote claims to qualification.

        Token listing metadata is untrusted. The bounded first-party fetcher
        enforces public-host, HTTPS, same-site redirect and response-size checks.
        Extracted Organization and Person JSON-LD remain review-only.
        """
        from urllib.parse import urlparse
        from bd_master.research.first_party import (
            inspect_first_party_page, fetch_discovered_research_pages,
        )
        from bd_master.new_company_research import extract_organization_identity_candidates
        from bd_master.research.people_discovery import extract_public_people_candidates

        links = candidate.get("links", [])
        websites = []
        for link in links if isinstance(links, list) else []:
            if not isinstance(link, dict) or str(link.get("type", "")).casefold() not in {
                "website", "web", "official", "homepage"
            }:
                continue
            value = link.get("url")
            if not isinstance(value, str):
                continue
            parsed = urlparse(value)
            try:
                standard_port = parsed.port in (None, 443)
            except ValueError:
                standard_port = False
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                    or parsed.password or not standard_port):
                continue
            normalized = f"https://{parsed.netloc}{parsed.path or '/'}"
            if normalized not in websites:
                websites.append(normalized)
        if not websites:
            return {
                "identity_research": {
                    "project_name": None, "official_website": None,
                    "status": "UNVERIFIED",
                    "reason": "NO_CANDIDATE_HTTPS_WEBSITE_LINK",
                },
                "first_party_research": {
                    "status": "UNAVAILABLE", "pages_attempted": 0,
                    "pages_fetched": 0, "organization_candidates": [],
                    "decision_maker_candidates": [], "observations": [],
                },
            }

        observations = []
        organizations = []
        people = []
        failures = []
        # One website and one page per token candidate: bounded, no recursive crawling.
        for website in websites[:1]:
            try:
                page = inspect_first_party_page(website, website, "company")
                observations.append({
                    "source_url": page.get("source_url"),
                    "page_title": page.get("page_title"),
                    "retrieved_at": page.get("retrieved_at"),
                    "text_excerpt": page.get("text", "")[:3000],
                    "review_status": "UNREVIEWED",
                    "qualification_effect": "NONE",
                })
                domain = urlparse(website).hostname or ""
                organizations.extend(extract_organization_identity_candidates(page, domain))
                people_result = extract_public_people_candidates(
                    official_website=website,
                    company_name=str(candidate.get("name") or candidate.get("symbol") or "Unverified project"),
                    page=page,
                )
                people.extend(people_result.get("candidates", []))
            except (ValueError, OSError, TimeoutError) as exc:
                failures.append({"website": website, "error_type": type(exc).__name__})
        page_batch = None
        if observations:
            try:
                # Follow only links discovered on the candidate's own homepage.
                # Small fixed budget: up to two leadership pages and one each
                # for issuer registry, market activity and payment infrastructure.
                page_batch = fetch_discovered_research_pages(
                    websites[0],
                    max_per_category=1,
                    include_categories=[
                        "issuer_asset_registry", "decision_makers",
                        "market_activity", "payment_infrastructure",
                    ],
                    category_limits={"decision_makers": 2},
                )
                for category, records in page_batch.get("pages", {}).items():
                    for record in records:
                        observation = record.get("observation")
                        if not isinstance(observation, dict):
                            continue
                        observations.append({
                            "source_url": observation.get("source_url"),
                            "page_title": observation.get("page_title"),
                            "retrieved_at": observation.get("retrieved_at"),
                            "text_excerpt": observation.get("text", "")[:3000],
                            "page_category": category,
                            "review_status": "UNREVIEWED",
                            "qualification_effect": "NONE",
                        })
                        if category == "decision_makers":
                            people_result = extract_public_people_candidates(
                                official_website=websites[0],
                                company_name=str(candidate.get("name") or candidate.get("symbol") or "Unverified project"),
                                page=observation,
                            )
                            people.extend(people_result.get("candidates", []))
            except (ValueError, OSError, TimeoutError) as exc:
                failures.append({"website": websites[0], "research_stage": "same_site_page_discovery", "error_type": type(exc).__name__})
        # Extract explicit first-party commercial wording as review candidates.
        # This is not independent corroboration and never changes qualification.
        from bd_master.qualification.first_party_verification import verify_first_party_page
        project_label = str(candidate.get("name") or candidate.get("symbol") or "Unverified project")
        commercial_claim_reviews = []
        for observation in observations:
            if not isinstance(observation.get("source_url"), str):
                continue
            page_for_review = {
                "source_url": observation["source_url"],
                "page_title": observation.get("page_title") or "",
                "text": observation.get("text_excerpt") or "",
                "retrieved_at": observation.get("retrieved_at"),
            }
            for pipeline in ("market_making_hft", "crypto_payments"):
                try:
                    review = verify_first_party_page(
                        {"name": project_label, "website": websites[0]},
                        page_for_review,
                        pipeline,
                    )
                except (TypeError, ValueError):
                    continue
                if review.get("verified_claims"):
                    commercial_claim_reviews.append({
                        "pipeline": pipeline,
                        "source_url": observation["source_url"],
                        "page_category": observation.get("page_category", "homepage"),
                        "retrieved_at": observation.get("retrieved_at"),
                        "claims": review["verified_claims"],
                        "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE",
                        "independent_corroboration": False,
                        "qualification_effect": "NONE",
                    })
        # De-duplicate explicit public people by normalized name, role and source.
        unique_people = {}
        for person in people:
            if not isinstance(person, dict):
                continue
            key = (
                str(person.get("full_name", "")).strip().casefold(),
                str(person.get("role", "")).strip().casefold(),
                str(person.get("source_url", "")).strip(),
            )
            if key[0] and key[1]:
                unique_people[key] = person
        people = list(unique_people.values())
        # Rank public contacts by published role alignment for each service.
        # This is routing assistance only, never proof of authority or qualification.
        from bd_master.qualification.service_matching import rank_service_contacts
        ranked_contacts = {
            "hft": rank_service_contacts(
                "hft-market-making", people, opportunity_type="hft",
            ),
            "market_making": rank_service_contacts(
                "hft-market-making", people, opportunity_type="market_making",
            ),
            "cex_dex_liquidity_management": rank_service_contacts(
                "hft-market-making", people, opportunity_type="cex_dex_liquidity_management",
            ),
            "crypto_payment_infrastructure": rank_service_contacts(
                "crypto-payment-infrastructure", people,
            ),
        }
        chosen = organizations[0] if len(organizations) == 1 else None
        return {
            "identity_research": {
                "project_name": chosen.get("company_name") if chosen else None,
                "official_website": chosen.get("official_website") if chosen else websites[0],
                "status": "IDENTITY_CANDIDATE_FOUND" if chosen else "UNVERIFIED",
                "organization_candidates": organizations,
                "token_issuer_ownership": "UNVERIFIED",
                "qualification_usable": False,
            },
            "first_party_research": {
                "status": "FETCHED_UNREVIEWED" if observations else "FETCH_FAILED",
                "pages_attempted": min(len(websites), 1),
                "pages_fetched": len(observations),
                "organization_candidates": organizations,
                "decision_maker_candidates": people,
                "service_aligned_public_contacts": ranked_contacts,
                "observations": observations,
                "same_site_page_research": page_batch,
                "research_page_count": len(observations),
                "decision_maker_candidate_count": len(people),
                "commercial_claim_reviews": commercial_claim_reviews,
                "commercial_claim_review_count": len(commercial_claim_reviews),
                "failures": failures,
                "persisted": False,
                "qualification_effect": "NONE",
                "limitations": [
                    "Candidate-supplied website links are unverified until independently attributed to the token issuer.",
                    "Homepage text and JSON-LD are observations, not accepted qualification evidence.",
                    "Person records are unreviewed; roles and decision authority are not inferred.",
                    "No contact is persisted, no email is guessed, and no outreach is sent.",
                ],
            },
        }
