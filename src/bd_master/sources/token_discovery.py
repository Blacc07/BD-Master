"""Free, read-only multi-source token/project discovery.

Normalizes public DEX Screener and GeckoTerminal discovery into research
candidates. This module deliberately does not resolve legal entities, infer
beneficial ownership, score commercial need, or qualify a prospect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEXSCREENER_BASE = "https://api.dexscreener.com"
GECKOTERMINAL_BASE = "https://api.geckoterminal.com/api/v2"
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


def _fetch_json(url: str, *, max_attempts: int = 3) -> object:
    """Fetch a fixed public API URL with bounded response and transient retries."""
    parsed = urlparse(url)
    try:
        safe_port = parsed.port in (None, 443)
    except ValueError:
        safe_port = False
    if parsed.scheme != "https" or parsed.hostname not in {
        "api.dexscreener.com", "api.geckoterminal.com"
    } or parsed.username or parsed.password or not safe_port:
        raise ValueError("Only approved public discovery API hosts are allowed")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 4:
        raise ValueError("max_attempts must be an integer from 1 to 4")
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json;version=20230203, application/json",
    })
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


def _items(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("data", "pairs", "tokens"):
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

    def __init__(self, fetch_json=_fetch_json):
        self._fetch_json = fetch_json

    def _get(self, url: str) -> object:
        return self._fetch_json(url)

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

    def discover(self, *, search_queries: tuple[str, ...] = (), gecko_pages: int = 1) -> DiscoveryBatch:
        """Run independent sources; preserve partial success and deduplicate by chain/address."""
        batch = DiscoveryBatch()
        jobs = [
            ("dexscreener_profiles", self.dexscreener_profiles),
            ("dexscreener_latest_boosts", self.dexscreener_latest_boosts),
            ("dexscreener_top_boosts", self.dexscreener_top_boosts),
        ]
        for query in search_queries:
            jobs.append((f"dexscreener_search:{query[:40]}", lambda q=query: self.dexscreener_search(q)))
        for page in range(1, gecko_pages + 1):
            jobs.append((f"geckoterminal_new_pools:{page}", lambda p=page: self.geckoterminal_new_pools(p)))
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
