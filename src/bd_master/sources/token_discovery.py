"""Free, read-only multi-source token/project discovery.

Normalizes verified public discovery feeds into research candidates. This
module does not resolve legal entities, infer beneficial ownership, score
commercial need, or qualify a prospect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
import math
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bd_master.research.market_gap_signals import detect_market_gap_signals


DEXSCREENER_BASE = "https://api.dexscreener.com"
GECKOTERMINAL_BASE = "https://api.geckoterminal.com/api/v2"
CMC_BASE = "https://pro-api.coinmarketcap.com"
DEXTOOLS_BASE = "https://public-api.dextools.io/v3"
DEFAULT_CMC_QUERIES = ("stablecoin", "payment", "exchange", "liquidity")
DEXTOOLS_CHAINS = ("ether", "bsc", "solana", "base", "arbitrum")
USER_AGENT = "BD-Master-PublicResearch/0.2"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 2_000_000
MAX_CANDIDATES = 1_000
MAX_GECKOTERMINAL_PAGE = 10


class TokenDiscoveryUnavailable(RuntimeError):
    """A public discovery source did not return a usable response."""


class _SameHostHTTPSRedirectHandler(HTTPRedirectHandler):
    """Reject cross-host, non-HTTPS, and non-standard-port redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = urlparse(req.full_url), urlparse(newurl)
        try:
            safe_port = target.port in (None, 443)
        except ValueError:
            safe_port = False
        if (target.scheme != "https" or not target.hostname
                or target.hostname.lower() != (original.hostname or "").lower()
                or target.username or target.password or not safe_port):
            raise TokenDiscoveryUnavailable("Source attempted an unsafe redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_json(url: str, *, headers: dict | None = None, max_attempts: int = 3) -> object:
    """Fetch a fixed public API URL with bounded response and transient retries."""
    parsed = urlparse(url)
    try:
        safe_port = parsed.port in (None, 443)
    except ValueError:
        safe_port = False
    if parsed.scheme != "https" or parsed.hostname not in {
        "api.dexscreener.com", "api.geckoterminal.com",
        "pro-api.coinmarketcap.com", "public-api.dextools.io", "api.binance.com", "api.exchange.coinbase.com",
    } or parsed.username or parsed.password or not safe_port:
        raise ValueError("Only approved public discovery API hosts are allowed")
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json;version=20230203, application/json",
    }
    for key, value in (headers or {}).items():
        if (not isinstance(key, str) or not isinstance(value, str)
                or len(key) > 80 or len(value) > 512
                or any(ord(char) < 32 or ord(char) == 127 for char in key + value)):
            raise ValueError("Invalid discovery request header")
        request_headers[key] = value
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 4:
        raise ValueError("max_attempts must be an integer from 1 to 4")
    request = Request(url, headers=request_headers)
    retryable = {408, 425, 429, 500, 502, 503, 504}
    for attempt in range(max_attempts):
        try:
            with build_opener(_SameHostHTTPSRedirectHandler()).open(
                request, timeout=TIMEOUT_SECONDS
            ) as response:
                if "json" not in response.headers.get("Content-Type", "").lower():
                    raise TokenDiscoveryUnavailable("Source returned non-JSON content")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as exc:
            if exc.code not in retryable or attempt + 1 >= max_attempts:
                raise TokenDiscoveryUnavailable(f"Discovery source HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt + 1 >= max_attempts:
                raise TokenDiscoveryUnavailable("Discovery source network failure") from exc
        time.sleep(min(0.5 * (2 ** attempt), 3.0))
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TokenDiscoveryUnavailable("Discovery response exceeded 2 MB")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TokenDiscoveryUnavailable("Discovery source returned invalid JSON") from exc


_CHAIN_ALIASES = {
    "eth": "ethereum", "ether": "ethereum", "ethereum": "ethereum",
    "sol": "solana", "solana": "solana",
    "bnb": "bsc", "binance-smart-chain": "bsc", "bsc": "bsc",
    "polygon-pos": "polygon", "polygon_pos": "polygon", "matic": "polygon",
    "polygon": "polygon", "arb": "arbitrum", "arbitrum": "arbitrum",
    "avax": "avalanche", "avalanche": "avalanche",
}


def _chain(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().casefold()
    return _CHAIN_ALIASES.get(normalized, normalized)


def _text(value: object, limit: int = 500) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:limit] if value else None


def _nonnegative(value: object) -> float | None:
    try:
        if isinstance(value, bool) or value is None:
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def _number(value: object) -> float | None:
    """Parse a finite signed number, for percentage changes that may be negative."""
    try:
        if isinstance(value, bool) or value is None:
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _items(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("data", "pairs", "tokens", "tks"):
            rows = payload.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    raise TokenDiscoveryUnavailable("Unexpected discovery response shape")


def _links(row: dict) -> list[dict]:
    result = []
    for link in row.get("links") or []:
        if isinstance(link, dict):
            url = _text(link.get("url"), 2_000)
            if url and url.startswith("https://"):
                result.append({
                    "type": _text(link.get("type"), 40),
                    "label": _text(link.get("label"), 100),
                    "url": url,
                })
    info = row.get("info")
    if isinstance(info, dict):
        for website in info.get("websites") or []:
            if isinstance(website, dict):
                url = _text(website.get("url"), 2_000)
                if url and url.startswith("https://"):
                    result.append({"type": "website", "label": None, "url": url})
        for social in info.get("socials") or []:
            if isinstance(social, dict):
                platform = _text(social.get("platform"), 40)
                handle = _text(social.get("handle"), 150)
                if platform and handle:
                    result.append({"type": platform, "label": None, "url": None, "handle": handle})
    return result[:30]


@dataclass
class DiscoveryBatch:
    candidates: list[dict] = field(default_factory=list)
    source_status: dict[str, dict] = field(default_factory=dict)
    observed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class PublicTokenDiscovery:
    """Aggregate public token profiles, boosts, pairs, and newly-created pools."""

    name = "BD Master public token discovery"

    def __init__(self, fetch_json=_fetch_json, fetch_json_with_headers=None, environ=None):
        self._fetch_json = fetch_json
        self._fetch_json_with_headers = fetch_json_with_headers or (
            (lambda url, headers: _fetch_json(url, headers=headers))
            if fetch_json is _fetch_json else (lambda url, headers: fetch_json(url))
        )
        self._environ = os.environ if environ is None else environ

    def _get(self, url: str) -> object:
        return self._fetch_json(url)

    def _get_with_headers(self, url: str, headers: dict) -> object:
        return self._fetch_json_with_headers(url, headers)

    def pumpfun_latest_tokens(self) -> list[dict]:
        """Reject the undocumented frontend feed; the official developer API is paid."""
        raise TokenDiscoveryUnavailable(
            "Pump.fun has no documented free token-market discovery endpoint; "
            "its official Developer API requires a paid subscription and is not used "
            "under BD Master's zero-cost policy."
        )

    def dexscreener_profiles(self) -> list[dict]:
        url = f"{DEXSCREENER_BASE}/token-profiles/latest/v1"
        return [self._normalize_dex(row, "dexscreener_token_profile", url)
                for row in _items(self._get(url))]

    def dexscreener_latest_boosts(self) -> list[dict]:
        url = f"{DEXSCREENER_BASE}/token-boosts/latest/v1"
        return [self._normalize_dex(row, "dexscreener_latest_boost", url)
                for row in _items(self._get(url))]

    def dexscreener_top_boosts(self) -> list[dict]:
        url = f"{DEXSCREENER_BASE}/token-boosts/top/v1"
        return [self._normalize_dex(row, "dexscreener_top_boost", url)
                for row in _items(self._get(url))]

    def dexscreener_search(self, query: str) -> list[dict]:
        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise ValueError("query must contain 1–100 characters")
        url = f"{DEXSCREENER_BASE}/latest/dex/search?{urlencode({'q': query.strip()})}"
        payload = self._get(url)
        rows = _items(payload)
        return [self._normalize_pair(row, "dexscreener_pair_search", url) for row in rows]

    def dexscreener_token_pairs(self, chain: str, addresses: list[str]) -> list[dict]:
        """Fetch pair metadata for exact token addresses from the public DEX Screener API."""
        if not isinstance(chain, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", chain):
            raise ValueError("chain must be a normalized public chain identifier")
        if not isinstance(addresses, list) or not 1 <= len(addresses) <= 30:
            raise ValueError("addresses must contain between 1 and 30 token addresses")
        clean = []
        for address in addresses:
            if not isinstance(address, str) or not re.fullmatch(r"(?:0x[a-fA-F0-9]{40}|[A-Za-z0-9]{20,100})", address):
                raise ValueError("token address has an unsupported format")
            if address not in clean:
                clean.append(address)
        path_addresses = quote(",".join(clean), safe=",")
        url = f"{DEXSCREENER_BASE}/tokens/v1/{quote(chain, safe='')}/{path_addresses}"
        return _items(self._get(url))

    def enrich_candidate_project_links(self, candidates: list[dict]) -> dict:
        """Recover official website/social metadata by exact chain and token address."""
        supported_chains = {
            "ethereum", "solana", "bsc", "base", "arbitrum",
            "polygon", "avalanche", "optimism",
        }
        grouped: dict[str, list[dict]] = {}
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            chain, address = candidate.get("chain_id"), candidate.get("token_address")
            if isinstance(chain, str) and chain in supported_chains and isinstance(address, str):
                if re.fullmatch(r"(?:0x[a-fA-F0-9]{40}|[A-Za-z0-9]{20,100})", address):
                    grouped.setdefault(chain, []).append(candidate)

        requests = successful = candidates_enriched = links_added = 0
        source_results = {}
        for chain, rows in grouped.items():
            by_address = {}
            for candidate in rows:
                address = candidate["token_address"]
                key = address.lower() if address.startswith("0x") else address
                by_address[key] = candidate
            addresses = list(dict.fromkeys(candidate["token_address"] for candidate in rows))
            for offset in range(0, len(addresses), 30):
                batch_addresses = addresses[offset:offset + 30]
                requests += 1
                try:
                    pairs = self.dexscreener_token_pairs(chain, batch_addresses)
                except Exception as exc:
                    source_results[f"dexscreener_token_metadata:{chain}"] = {
                        "status": "UNAVAILABLE", "error": type(exc).__name__,
                    }
                    continue
                successful += len(pairs)
                for pair in pairs:
                    if not isinstance(pair, dict):
                        continue
                    base = pair.get("baseToken") if isinstance(pair.get("baseToken"), dict) else {}
                    base_address = base.get("address")
                    if not isinstance(base_address, str):
                        continue
                    key = base_address.lower() if base_address.startswith("0x") else base_address
                    candidate = by_address.get(key)
                    if candidate is None:
                        continue
                    discovered_links = _links(pair)
                    existing = candidate.get("links") if isinstance(candidate.get("links"), list) else []
                    seen = {
                        (str(item.get("type") or "").casefold(), str(item.get("url") or "").casefold(),
                         str(item.get("handle") or "").casefold())
                        for item in existing if isinstance(item, dict)
                    }
                    additions = []
                    for item in discovered_links:
                        item_key = (
                            str(item.get("type") or "").casefold(),
                            str(item.get("url") or "").casefold(),
                            str(item.get("handle") or "").casefold(),
                        )
                        if item_key not in seen:
                            seen.add(item_key)
                            additions.append(item)
                    if additions:
                        candidate["links"] = (existing + additions)[:30]
                        links_added += len(additions)
                        candidates_enriched += 1
                    candidate.setdefault("project_metadata_source_urls", [])
                    metadata_url = f"{DEXSCREENER_BASE}/tokens/v1/{chain}/" + ",".join(batch_addresses)
                    if metadata_url not in candidate["project_metadata_source_urls"]:
                        candidate["project_metadata_source_urls"].append(metadata_url)
            if f"dexscreener_token_metadata:{chain}" not in source_results:
                source_results[f"dexscreener_token_metadata:{chain}"] = {
                    "status": "OK", "pair_records": successful,
                    "candidates_enriched": candidates_enriched, "links_added": links_added,
                }
        return {
            "requests": requests, "pair_records": successful,
            "candidates_enriched": candidates_enriched, "links_added": links_added,
            "source_status": source_results,
        }

    def geckoterminal_new_pools(self, page: int = 1) -> list[dict]:
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= MAX_GECKOTERMINAL_PAGE:
            raise ValueError("page must be an integer from 1 to 10")
        url = f"{GECKOTERMINAL_BASE}/networks/new_pools?{urlencode({'page': page, 'include': 'base_token,quote_token,dex,network'})}"
        payload = self._get(url)
        rows = _items(payload)
        included = payload.get("included", []) if isinstance(payload, dict) else []
        related = {}
        for item in included if isinstance(included, list) else []:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                related[item["id"]] = item
        return [self._normalize_pool(row, related, url) for row in rows]

    def coinmarketcap_dex_search(self, query: str) -> list[dict]:
        """Use CoinMarketCap's free Basic authenticated DEX token search endpoint."""
        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise ValueError("CoinMarketCap query must contain 1–100 characters")
        key = self._environ.get("CMC_API_KEY")
        if not key:
            raise ValueError("CMC_API_KEY is required for commercial CoinMarketCap API use")
        url = f"{CMC_BASE}/v1/dex/search?{urlencode({'q': query.strip(), 'limit': 100})}"
        payload = self._get_with_headers(url, {"X-CMC_PRO_API_KEY": key})
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        rows = data.get("tks", []) if isinstance(data, dict) else []
        if not isinstance(rows, list):
            raise TokenDiscoveryUnavailable("Unexpected CoinMarketCap DEX search response")
        return [
            self._normalize_cmc_dex_token(row, url)
            for row in rows if isinstance(row, dict)
        ]

    @staticmethod
    def _normalize_cmc_dex_token(row: dict, source_url: str) -> dict:
        return {
            "chain_id": _chain(row.get("plt")),
            "token_address": _text(row.get("addr"), 200),
            "token_name": _text(row.get("n"), 160),
            "token_symbol": _text(row.get("s"), 40),
            "project_url": None,
            "description": None,
            "links": [],
            "signals": ["coinmarketcap_dex_search"],
            "source_urls": [source_url],
            "market_observations": {
                "cmc_platform_id": _nonnegative(row.get("pltId")),
                "cmc_token_id": _nonnegative(row.get("cid")),
                "price_usd": _nonnegative(row.get("pu")),
                "price_change_24h_pct": _number(row.get("pc24h")),
                "dex_market_volume_24h_usd": _nonnegative(row.get("v24h")),
                "fdv_usd": _nonnegative(row.get("fdv")),
                "market_cap_usd": _nonnegative(row.get("mc")),
                "dex_market_liquidity_usd": _nonnegative(row.get("liq")),
                "cmc_dex_metric_scope": "TOKEN_DEX_SEARCH_AGGREGATE",
                "unique_traders_24h": _nonnegative(row.get("ut24h")),
            },
            "qualification_usable": False,
            "qualification_warning": "CoinMarketCap DEX search is a token/market observation, not proof of company identity or commercial need.",
        }

    def dextools_hotpairs(self, chain: str) -> list[dict]:
        """Fetch DEXTools Free-tier hot pairs for one supported chain."""
        if chain not in DEXTOOLS_CHAINS:
            raise ValueError(f"Unsupported DEXTools chain: {chain}")
        key = self._environ.get("DEXTOOLS_API_KEY")
        if not key:
            return []
        url = f"{DEXTOOLS_BASE}/features/{chain}/hotpairs"
        payload = self._get_with_headers(url, {"X-API-Key": key})
        rows = _items(payload)
        return [self._normalize_dextools_pair(row, chain, url) for row in rows]

    @staticmethod
    def _normalize_dextools_pair(row: dict, chain: str, source_url: str) -> dict:
        token = row.get("mainToken") if isinstance(row.get("mainToken"), dict) else {}
        return {
            "chain_id": _chain(chain),
            "token_address": _text(token.get("address"), 200),
            "token_name": _text(token.get("name"), 160),
            "token_symbol": _text(token.get("symbol"), 40),
            "project_url": None,
            "description": None,
            "links": [],
            "signals": ["dextools_hotpair"],
            "source_urls": [source_url],
            "market_observations": {
                "pair_address": _text(row.get("address"), 200),
                "exchange": _text(row.get("exchangeName"), 100),
                "rank": _nonnegative(row.get("rank")),
                "pool_created_at": _text(row.get("creationTime"), 80),
                "fee": _nonnegative(row.get("fee")),
            },
            "qualification_usable": False,
            "qualification_warning": "DEXTools hot-pair ranking is a market activity observation, not evidence of service need.",
        }

    @staticmethod
    def _normalize_dex(row: dict, signal_type: str, source_url: str) -> dict:
        return {
            "chain_id": _chain(row.get("chainId")),
            "token_address": _text(row.get("tokenAddress"), 200),
            "token_name": _text(row.get("name"), 160),
            "token_symbol": _text(row.get("symbol"), 40),
            "project_url": _text(row.get("url"), 2_000),
            "description": _text(row.get("description"), 2_000),
            "links": _links(row),
            "signals": [signal_type],
            "source_urls": [source_url],
            "market_observations": {
                "boost_amount": _nonnegative(row.get("amount")),
                "boost_total_amount": _nonnegative(row.get("totalAmount")),
            },
            "qualification_usable": False,
            "qualification_warning": "Token discovery and paid boosts are research signals, not proof of company identity or service need.",
        }

    @staticmethod
    def _normalize_pair(row: dict, signal_type: str, source_url: str) -> dict:
        base = row.get("baseToken") if isinstance(row.get("baseToken"), dict) else {}
        liquidity = row.get("liquidity") if isinstance(row.get("liquidity"), dict) else {}
        volume = row.get("volume") if isinstance(row.get("volume"), dict) else {}
        candidate = {
            "chain_id": _chain(row.get("chainId")),
            "token_address": _text(base.get("address"), 200),
            "token_name": _text(base.get("name"), 160),
            "token_symbol": _text(base.get("symbol"), 40),
            "project_url": _text(row.get("url"), 2_000),
            "description": None,
            "links": _links(row),
            "signals": [signal_type],
            "source_urls": [source_url],
            "market_observations": {
                "dex": _text(row.get("dexId"), 80),
                "pair_address": _text(row.get("pairAddress"), 200),
                "dex_pool_liquidity_usd": _nonnegative(liquidity.get("usd")),
                "dex_pool_volume_24h_usd": _nonnegative(volume.get("h24")),
                "fdv_usd": _nonnegative(row.get("fdv")),
                "market_cap_usd": _nonnegative(row.get("marketCap")),
                "pair_created_at_ms": _nonnegative(row.get("pairCreatedAt")),
            },
            "qualification_usable": False,
            "qualification_warning": "DEX pair metrics are venue observations; they do not establish company ownership, account control, or service need.",
        }
        return candidate

    @staticmethod
    def _normalize_pool(row: dict, included: dict, source_url: str) -> dict:
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        relationships = row.get("relationships") if isinstance(row.get("relationships"), dict) else {}
        base_rel = relationships.get("base_token") if isinstance(relationships.get("base_token"), dict) else {}
        base_data = base_rel.get("data") if isinstance(base_rel.get("data"), dict) else {}
        token = included.get(base_data.get("id"), {})
        token_attrs = token.get("attributes") if isinstance(token.get("attributes"), dict) else {}
        return {
            "chain_id": _chain((row.get("id") or "").split("_", 1)[0]),
            "token_address": _text(token_attrs.get("address"), 200),
            "token_name": _text(token_attrs.get("name"), 160),
            "token_symbol": _text(token_attrs.get("symbol"), 40),
            "project_url": None,
            "description": None,
            "links": [],
            "signals": ["geckoterminal_new_pool"],
            "source_urls": [source_url],
            "market_observations": {
                "pool_id": _text(row.get("id"), 300),
                "pool_name": _text(attrs.get("name"), 160),
                "pool_address": _text(attrs.get("address"), 200),
                "pool_created_at": _text(attrs.get("pool_created_at"), 80),
                "reserve_usd": _nonnegative(attrs.get("reserve_in_usd")),
                "dex_pool_liquidity_usd": _nonnegative(attrs.get("reserve_in_usd")),
                "dex_pool_volume_24h_usd": _nonnegative(
                    (attrs.get("volume_usd") or {}).get("h24")
                    if isinstance(attrs.get("volume_usd"), dict) else None
                ),
                "fdv_usd": _nonnegative(attrs.get("fdv_usd")),
            },
            "qualification_usable": False,
            "qualification_warning": "A newly indexed pool is a discovery lead only; token-to-company attribution and commercial need require independent review.",
        }


    @staticmethod
    def _orderbook_metrics(bids: list, asks: list) -> dict:
        def levels(rows):
            parsed = []
            for row in rows[:500]:
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    continue
                price, quantity = _nonnegative(row[0]), _nonnegative(row[1])
                if price is not None and price > 0 and quantity is not None:
                    parsed.append((price, quantity))
            return parsed

        bid_levels, ask_levels = levels(bids), levels(asks)
        if not bid_levels or not ask_levels:
            raise TokenDiscoveryUnavailable("Order book has no usable two-sided depth")
        best_bid = max(price for price, _ in bid_levels)
        best_ask = min(price for price, _ in ask_levels)
        if best_ask <= best_bid:
            raise TokenDiscoveryUnavailable("Order book is crossed or locked")
        mid = (best_bid + best_ask) / 2
        spread_bps = ((best_ask - best_bid) / mid) * 10_000

        def notional_within(levels_, lower, upper):
            return sum(price * quantity for price, quantity in levels_ if lower <= price <= upper)

        bid_depth = notional_within(bid_levels, mid * 0.99, mid)
        ask_depth = notional_within(ask_levels, mid, mid * 1.01)
        result = {
            "best_bid": best_bid,
            "best_ask": best_ask,
            "mid_price": mid,
            "spread_bps": spread_bps,
            "bid_notional_within_1pct_usd": bid_depth,
            "ask_notional_within_1pct_usd": ask_depth,
            "total_notional_within_1pct_usd": bid_depth + ask_depth,
            "depth_band": "THIN" if bid_depth + ask_depth < 25_000 else "MODERATE" if bid_depth + ask_depth < 250_000 else "DEEP",
        }
        for band_bps in (50, 100, 200):
            lower = mid * (1 - band_bps / 10_000)
            upper = mid * (1 + band_bps / 10_000)
            bid_band = notional_within(bid_levels, lower, mid)
            ask_band = notional_within(ask_levels, mid, upper)
            result[f"bid_quote_notional_within_{band_bps}bps"] = bid_band
            result[f"ask_quote_notional_within_{band_bps}bps"] = ask_band
            result[f"total_quote_notional_within_{band_bps}bps"] = bid_band + ask_band
        return result

    def cex_orderbook_snapshot(self, exchange: str, symbol: str) -> dict:
        """Read public spot order books; no keys, trading, or account access."""
        if not isinstance(symbol, str) or not symbol or len(symbol) > 24:
            raise ValueError("symbol must contain 1–24 characters")
        if exchange == "binance":
            if not re.fullmatch(r"[A-Z0-9]{3,24}", symbol):
                raise ValueError("Binance symbol must be uppercase alphanumeric")
            url = f"https://api.binance.com/api/v3/depth?{urlencode({'symbol': symbol, 'limit': 100})}"
            payload = self._get(url)
            bids, asks = (payload.get("bids", []), payload.get("asks", [])) if isinstance(payload, dict) else ([], [])
        elif exchange == "coinbase":
            if not re.fullmatch(r"[A-Z0-9]{2,12}-[A-Z0-9]{2,12}", symbol):
                raise ValueError("Coinbase product must use BASE-QUOTE format")
            url = f"https://api.exchange.coinbase.com/products/{symbol}/book?level=2"
            payload = self._get(url)
            bids, asks = (payload.get("bids", []), payload.get("asks", [])) if isinstance(payload, dict) else ([], [])
        else:
            raise ValueError("exchange must be binance or coinbase")
        metrics = self._orderbook_metrics(bids, asks)
        return {
            "exchange": exchange,
            "symbol": symbol,
            "source_url": url,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            **metrics,
            "qualification_effect": "NONE",
            "interpretation": "A single public spot-book snapshot; depth and spread can change rapidly and do not prove issuer control or demand.",
        }

    def cex_orderbook_research(self, symbols: list[str], *, max_symbols: int = 20) -> dict:
        """Collect bounded public books for common USD/USDT spot pairs."""
        if not isinstance(symbols, list) or isinstance(max_symbols, bool) or not isinstance(max_symbols, int) or not 1 <= max_symbols <= 20:
            raise ValueError("symbols must be a list and max_symbols must be 1–20")
        rows, errors = [], []
        seen = set()
        for raw in symbols[:max_symbols]:
            if not isinstance(raw, str):
                continue
            base = raw.strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{2,12}", base) or base in seen:
                continue
            seen.add(base)
            for exchange, pair in (("binance", f"{base}USDT"), ("coinbase", f"{base}-USD")):
                try:
                    rows.append(self.cex_orderbook_snapshot(exchange, pair))
                except Exception as exc:
                    errors.append({"exchange": exchange, "symbol": pair, "error": type(exc).__name__})
        return {
            "record_type": "PUBLIC_CEX_ORDERBOOK_RESEARCH",
            "snapshot_count": len(rows),
            "snapshots": rows,
            "errors": errors,
            "safety": {"read_only": True, "api_key_required": False, "orders_placed": False, "qualification_effect": "NONE"},
        }


    @staticmethod
    def attach_cex_orderbook_research(candidates: list[dict], report: dict, *, observed_at: str | None = None) -> int:
        """Attach matching public-book snapshots and recompute market-gap assessments."""
        snapshots = report.get("snapshots", []) if isinstance(report, dict) else []
        by_symbol = {}
        for snapshot in snapshots:
            if not isinstance(snapshot, dict):
                continue
            symbol = snapshot.get("symbol", "")
            base = symbol.split("-", 1)[0] if "-" in symbol else symbol.removesuffix("USDT")
            if base:
                by_symbol.setdefault(base.upper(), []).append(snapshot)
        attached = 0
        candidate_counts = {}
        for candidate in candidates:
            symbol = candidate.get("token_symbol")
            if isinstance(symbol, str):
                candidate_counts[symbol.upper()] = candidate_counts.get(symbol.upper(), 0) + 1
        for candidate in candidates:
            symbol = candidate.get("token_symbol")
            if (not isinstance(symbol, str) or symbol.upper() not in by_symbol
                    or candidate_counts.get(symbol.upper()) != 1):
                continue
            rows = by_symbol[symbol.upper()]
            observations = candidate.setdefault("market_observations", {})
            observations["cex_orderbook_snapshots"] = rows
            observations["cex_spread_bps_max"] = max(row["spread_bps"] for row in rows)
            observations["cex_depth_1pct_usd_min"] = min(row["total_notional_within_1pct_usd"] for row in rows)
            for band_bps in (50, 100, 200):
                for side in ("bid", "ask", "total"):
                    key = f"{side}_quote_notional_within_{band_bps}bps"
                    observations[f"cex_{side}_depth_{band_bps}bps_quote_notional_min"] = min(
                        row[key] for row in rows if isinstance(row.get(key), (int, float))
                    ) if any(isinstance(row.get(key), (int, float)) for row in rows) else None
            observations["cex_asset_mapping_verified"] = False
            observations["cex_asset_mapping_status"] = "SYMBOL_ONLY_UNVERIFIED"
            candidate["market_gap_assessment"] = detect_market_gap_signals(
                candidate, observed_at=observed_at
            )
            attached += 1
        return attached

    def discover(
        self, *, search_queries: tuple[str, ...] = (), gecko_pages: int = 0,
        cmc_queries: tuple[str, ...] = DEFAULT_CMC_QUERIES,
        enable_cmc_api: bool = False, enable_dextools_api: bool = False,
    ) -> DiscoveryBatch:
        """Run free and optional free-tier sources; preserve partial success and deduplicate."""
        batch = DiscoveryBatch()
        batch.source_status["pumpfun_recent_tokens"] = {
            "status": "SKIPPED_PAID_OR_UNDOCUMENTED",
            "reason": (
                "The official Pump.fun Developer API is paid and its documented scope "
                "does not provide a free token-market feed; the undocumented frontend route is disabled."
            ),
        }
        jobs = [
            ("dexscreener_profiles", self.dexscreener_profiles),
            ("dexscreener_latest_boosts", self.dexscreener_latest_boosts),
            ("dexscreener_top_boosts", self.dexscreener_top_boosts),
        ]
        for query in search_queries:
            jobs.append((f"dexscreener_search:{query[:40]}", lambda q=query: self.dexscreener_search(q)))
        if enable_cmc_api and self._environ.get("CMC_API_KEY"):
            for query in cmc_queries:
                jobs.append((f"coinmarketcap_dex_search:{query[:40]}", lambda q=query: self.coinmarketcap_dex_search(q)))
        else:
            batch.source_status["coinmarketcap_dex_search"] = {
                "status": "SKIPPED_NO_KEY" if enable_cmc_api else "SKIPPED_NOT_OPTED_IN",
                "required_env": "CMC_API_KEY",
            }
        batch.source_status["coingecko_demo_api"] = {
            "status": "SKIPPED_LICENSE_POLICY",
            "reason": "CoinGecko Demo is non-commercial; paid commercial tiers violate the $0 policy.",
        }
        if gecko_pages == 0:
            batch.source_status["geckoterminal_new_pools"] = {
                "status": "SKIPPED_NOT_OPTED_IN",
                "reason": "GeckoTerminal API-specific commercial-use terms remain unverified.",
            }
        for page in range(1, gecko_pages + 1):
            jobs.append((f"geckoterminal_new_pools:{page}", lambda p=page: self.geckoterminal_new_pools(p)))

        if enable_dextools_api and self._environ.get("DEXTOOLS_API_KEY"):
            for chain in DEXTOOLS_CHAINS:
                jobs.append((f"dextools_hotpairs:{chain}", lambda c=chain: self.dextools_hotpairs(c)))
        else:
            batch.source_status["dextools_hotpairs"] = {
                "status": "SKIPPED_NO_KEY" if enable_dextools_api else "SKIPPED_NOT_OPTED_IN",
                "required_env": "DEXTOOLS_API_KEY",
            }
        merged: dict[str, dict] = {}
        for label, operation in jobs:
            try:
                rows = operation()
                batch.source_status[label] = {"status": "OK", "records": len(rows)}
            except Exception as exc:
                batch.source_status[label] = {
                    "status": "UNAVAILABLE",
                    "error": type(exc).__name__,
                }
                continue
            for row in rows:
                chain, address = row.get("chain_id"), row.get("token_address")
                if not chain or not address:
                    continue
                key = f"{chain.lower()}:{address.lower() if address.lower().startswith('0x') else address}"
                if key not in merged:
                    if len(merged) >= MAX_CANDIDATES:
                        continue
                    merged[key] = row
                else:
                    existing = merged[key]
                    existing["signals"] = sorted(set(existing["signals"]) | set(row["signals"]))
                    existing["source_urls"] = sorted(set(existing["source_urls"]) | set(row["source_urls"]))
                    if not existing.get("project_url") and row.get("project_url"):
                        existing["project_url"] = row["project_url"]
                    if not existing.get("description") and row.get("description"):
                        existing["description"] = row["description"]
                    for name, value in row.get("market_observations", {}).items():
                        if value is not None and existing["market_observations"].get(name) is None:
                            existing["market_observations"][name] = value
                    existing["links"] = (existing.get("links", []) + row.get("links", []))[:30]
        batch.candidates = list(merged.values())
        if batch.candidates:
            metadata_research = self.enrich_candidate_project_links(batch.candidates)
            batch.source_status.update(metadata_research.get("source_status", {}))
            batch.source_status["dexscreener_token_metadata_summary"] = {
                key: value for key, value in metadata_research.items() if key != "source_status"
            }
        for candidate in batch.candidates:
            candidate["market_gap_assessment"] = detect_market_gap_signals(
                candidate, observed_at=batch.observed_at
            )
        return batch
