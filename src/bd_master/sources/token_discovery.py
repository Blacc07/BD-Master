"""Free, read-only multi-source token/project discovery.

The Pump.fun recent-token adapter is adapted from IsobaraSAM/DexHunter (MIT);
its fabricated liquidity and volume estimates are intentionally not carried over.
Normalizes public discovery feeds into research candidates. This module deliberately does not resolve legal entities, infer
beneficial ownership, score commercial need, or qualify a prospect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEXSCREENER_BASE = "https://api.dexscreener.com"
GECKOTERMINAL_BASE = "https://api.geckoterminal.com/api/v2"
COINGECKO_BASE = "https://api.coingecko.com/api/v3"
CMC_BASE = "https://pro-api.coinmarketcap.com/public-api"
DEXTOOLS_BASE = "https://public-api.dextools.io/v3"
PUMPFUN_BASE = "https://frontend-api.pump.fun"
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
        "api.dexscreener.com", "api.geckoterminal.com", "api.coingecko.com",
        "pro-api.coinmarketcap.com", "public-api.dextools.io", "frontend-api.pump.fun",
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
        """Read Pump.fun's public recent-token feed; never synthesize market metrics."""
        url = f"{PUMPFUN_BASE}/coins?limit=40&sort=last_trade_timestamp"
        rows = _items(self._get(url))
        return [self._normalize_pumpfun_token(row, url) for row in rows]

    @staticmethod
    def _normalize_pumpfun_token(row: dict, source_url: str) -> dict:
        address = _text(row.get("mint") or row.get("address"), 200)
        links = []
        website = _text(row.get("website"), 2_000)
        if website and website.startswith("https://"):
            links.append({"type": "website", "label": None, "url": website})
        twitter = _text(row.get("twitter"), 500)
        if twitter and twitter.startswith("https://"):
            links.append({"type": "twitter", "label": None, "url": twitter})
        telegram = _text(row.get("telegram"), 500)
        if telegram and telegram.startswith("https://"):
            links.append({"type": "telegram", "label": None, "url": telegram})
        launchpad_url = f"https://pump.fun/coin/{address}" if address else None
        return {
            "chain_id": "solana",
            "token_address": address,
            "token_name": _text(row.get("name"), 160),
            "token_symbol": _text(row.get("symbol"), 40),
            "project_url": website,
            "description": _text(row.get("description"), 2_000),
            "links": links,
            "signals": ["pumpfun_recent_token"],
            "source_urls": [source_url],
            "market_observations": {
                "launchpad_url": launchpad_url,
                "created_timestamp": _nonnegative(row.get("created_timestamp")),
                "pumpfun_reported_market_cap_usd": _nonnegative(row.get("usd_market_cap")),
                "reply_count": _nonnegative(row.get("reply_count")),
                "is_currently_live": row.get("is_currently_live")
                    if isinstance(row.get("is_currently_live"), bool) else None,
                "complete": row.get("complete") if isinstance(row.get("complete"), bool) else None,
                "raydium_pool": _text(row.get("raydium_pool"), 200),
            },
            "qualification_usable": False,
            "qualification_warning": "Pump.fun launchpad presence and its reported market-cap field do not establish independent market metrics, company identity, or market-making demand.",
        }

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

    def coingecko_recently_updated_tokens(self) -> list[dict]:
        """Fetch CoinGecko's Demo-tier recently updated token metadata."""
        key = self._environ.get("COINGECKO_DEMO_API_KEY")
        if not key:
            return []
        url = f"{COINGECKO_BASE}/onchain/tokens/info_recently_updated?include=network"
        payload = self._get_with_headers(url, {"x-cg-demo-api-key": key})
        rows = _items(payload)
        included = payload.get("included", []) if isinstance(payload, dict) else []
        networks = {
            item.get("id"): item for item in included
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        return [self._normalize_coingecko_token(row, networks, url) for row in rows]

    @staticmethod
    def _normalize_coingecko_token(row: dict, networks: dict, source_url: str) -> dict:
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        relationships = row.get("relationships") if isinstance(row.get("relationships"), dict) else {}
        network_rel = relationships.get("network") if isinstance(relationships.get("network"), dict) else {}
        network_data = network_rel.get("data") if isinstance(network_rel.get("data"), dict) else {}
        network_id = _text(network_data.get("id"), 80)
        links = []
        websites = attrs.get("websites") if isinstance(attrs.get("websites"), list) else []
        for website in websites[:10]:
            if isinstance(website, str) and website.startswith("https://"):
                links.append({"type": "website", "label": None, "url": website[:2_000]})
        for field, kind, prefix in (
            ("twitter_handle", "twitter", "https://x.com/"),
            ("telegram_handle", "telegram", "https://t.me/"),
        ):
            handle = _text(attrs.get(field), 150)
            if handle:
                links.append({"type": kind, "label": None, "url": prefix + handle.lstrip("@")})
        return {
            "chain_id": network_id,
            "token_address": _text(attrs.get("address"), 200),
            "token_name": _text(attrs.get("name"), 160),
            "token_symbol": _text(attrs.get("symbol"), 40),
            "project_url": next((item["url"] for item in links if item["type"] == "website"), None),
            "description": _text(attrs.get("description"), 2_000),
            "links": links[:30],
            "signals": ["coingecko_recently_updated_token"],
            "source_urls": [source_url],
            "market_observations": {
                "coingecko_coin_id": _text(attrs.get("coingecko_coin_id"), 160),
                "metadata_updated_at": _text(attrs.get("metadata_updated_at"), 80),
                "geckoterminal_score": _nonnegative(attrs.get("gt_score")),
                "network_name": _text(
                    ((networks.get(network_id) or {}).get("attributes") or {}).get("name"), 100
                ),
            },
            "qualification_usable": False,
            "qualification_warning": "CoinGecko recently-updated metadata is not proof of a new listing, company identity, or buying intent.",
        }

    def coinmarketcap_dex_search(self, query: str) -> list[dict]:
        """Use CoinMarketCap's no-key public DEX token search endpoint."""
        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise ValueError("CoinMarketCap query must contain 1–100 characters")
        key = self._environ.get("CMC_API_KEY")
        base = CMC_BASE if key else f"{CMC_BASE}/public-api"
        url = f"{base}/v1/dex/search?{urlencode({'q': query.strip(), 'limit': 100})}"
        payload = (
            self._get_with_headers(url, {"X-CMC_PRO_API_KEY": key})
            if key else self._get(url)
        )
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
            "chain_id": _text(row.get("plt"), 80),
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
                "volume_24h_usd": _nonnegative(row.get("v24h")),
                "fdv_usd": _nonnegative(row.get("fdv")),
                "market_cap_usd": _nonnegative(row.get("mc")),
                "liquidity_usd": _nonnegative(row.get("liq")),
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
            "chain_id": chain,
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
            "qualification_warning": "DEXTools hot-pair ranking is a market activity observation, not evidence of buyer intent.",
        }

    @staticmethod
    def _normalize_dex(row: dict, signal_type: str, source_url: str) -> dict:
        return {
            "chain_id": _text(row.get("chainId"), 80),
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
            "qualification_warning": "Token discovery and paid boosts are research signals, not proof of company identity, buying intent, or service need.",
        }

    @staticmethod
    def _normalize_pair(row: dict, signal_type: str, source_url: str) -> dict:
        base = row.get("baseToken") if isinstance(row.get("baseToken"), dict) else {}
        liquidity = row.get("liquidity") if isinstance(row.get("liquidity"), dict) else {}
        volume = row.get("volume") if isinstance(row.get("volume"), dict) else {}
        candidate = {
            "chain_id": _text(row.get("chainId"), 80),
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
                "liquidity_usd": _nonnegative(liquidity.get("usd")),
                "volume_24h_usd": _nonnegative(volume.get("h24")),
                "fdv_usd": _nonnegative(row.get("fdv")),
                "market_cap_usd": _nonnegative(row.get("marketCap")),
                "pair_created_at_ms": _nonnegative(row.get("pairCreatedAt")),
            },
            "qualification_usable": False,
            "qualification_warning": "DEX pair metrics are venue observations; they do not establish company ownership, account control, or procurement intent.",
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
            "chain_id": _text((row.get("id") or "").split("_", 1)[0], 80),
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
                "volume_24h_usd": _nonnegative(
                    (attrs.get("volume_usd") or {}).get("h24")
                    if isinstance(attrs.get("volume_usd"), dict) else None
                ),
                "fdv_usd": _nonnegative(attrs.get("fdv_usd")),
            },
            "qualification_usable": False,
            "qualification_warning": "A newly indexed pool is a discovery lead only; token-to-company attribution and commercial need require independent review.",
        }

    def discover(
        self, *, search_queries: tuple[str, ...] = (), gecko_pages: int = 1,
        cmc_queries: tuple[str, ...] = DEFAULT_CMC_QUERIES,
    ) -> DiscoveryBatch:
        """Run free and optional free-tier sources; preserve partial success and deduplicate."""
        batch = DiscoveryBatch()
        jobs = [
            ("pumpfun_recent_tokens", self.pumpfun_latest_tokens),
            ("dexscreener_profiles", self.dexscreener_profiles),
            ("dexscreener_latest_boosts", self.dexscreener_latest_boosts),
            ("dexscreener_top_boosts", self.dexscreener_top_boosts),
        ]
        for query in search_queries:
            jobs.append((f"dexscreener_search:{query[:40]}", lambda q=query: self.dexscreener_search(q)))
        for query in cmc_queries:
            jobs.append((f"coinmarketcap_dex_search:{query[:40]}", lambda q=query: self.coinmarketcap_dex_search(q)))
        for page in range(1, gecko_pages + 1):
            jobs.append((f"geckoterminal_new_pools:{page}", lambda p=page: self.geckoterminal_new_pools(p)))

        if self._environ.get("COINGECKO_DEMO_API_KEY"):
            jobs.append(("coingecko_recently_updated_tokens", self.coingecko_recently_updated_tokens))
        else:
            batch.source_status["coingecko_recently_updated_tokens"] = {
                "status": "SKIPPED_NO_KEY", "required_env": "COINGECKO_DEMO_API_KEY",
            }
        if self._environ.get("DEXTOOLS_API_KEY"):
            for chain in DEXTOOLS_CHAINS:
                jobs.append((f"dextools_hotpairs:{chain}", lambda c=chain: self.dextools_hotpairs(c)))
        else:
            batch.source_status["dextools_hotpairs"] = {
                "status": "SKIPPED_NO_KEY", "required_env": "DEXTOOLS_API_KEY",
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
        return batch
