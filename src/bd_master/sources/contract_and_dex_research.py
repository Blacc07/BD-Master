"""Read-only contract verification and DEX market observations.

These adapters require exact chain/address identifiers supplied by the
candidate research workflow. They do not discover or attribute contracts.
"""
from __future__ import annotations

import json
import re
import time
import threading
from decimal import Decimal, InvalidOperation
from copy import deepcopy
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


SOURCIFY_BASE = "https://sourcify.dev/server"
DEXSCREENER_BASE = "https://api.dexscreener.com"
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 2_000_000
_EVM_ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
_CHAIN_ID = re.compile(r"^[1-9][0-9]{0,8}$")
_CHAIN_SLUG = re.compile(r"^[a-z0-9-]{2,40}$")
_TOKEN_ADDRESS = re.compile(r"^[A-Za-z0-9_-]{20,100}$")
_MOVE_TYPE_IDENTIFIER = re.compile(r"^0x[0-9a-fA-F]{1,64}::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*$")


class ResearchSourceUnavailable(RuntimeError):
    """A public source failed or returned data that cannot be trusted."""


class _TTLJsonCache:
    """Small per-adapter GET cache to reduce duplicate public API calls."""

    def __init__(self, fetch_json, *, ttl_seconds: float = 15.0, max_entries: int = 256):
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or not 0 <= ttl_seconds <= 300:
            raise ValueError("cache TTL must be between zero and 300 seconds")
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or not 1 <= max_entries <= 2048:
            raise ValueError("cache max_entries must be between 1 and 2048")
        self._fetch_json = fetch_json
        self._ttl = float(ttl_seconds)
        self._max_entries = max_entries
        self._entries = {}
        self._lock = threading.RLock()

    def fetch_with_metadata(self, url: str):
        if self._ttl == 0:
            payload = self._fetch_json(url)
            return deepcopy(payload), datetime.now(timezone.utc).isoformat()
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(url)
            if entry and now < entry[0]:
                return deepcopy(entry[1]), entry[2]
            if entry:
                self._entries.pop(url, None)
        payload = self._fetch_json(url)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._entries[url] = (
                time.monotonic() + self._ttl, deepcopy(payload), retrieved_at
            )
            while len(self._entries) > self._max_entries:
                self._entries.pop(next(iter(self._entries)))
        return deepcopy(payload), retrieved_at

    def __call__(self, url: str):
        payload, _ = self.fetch_with_metadata(url)
        return payload


def _read_json(url: str, *, not_found_is_none: bool = False):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    raw = None
    # Small bounded backoff for transient throttling/provider failures. Never
    # spin indefinitely or sleep according to an untrusted unbounded header.
    for attempt in range(3):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                if "json" not in response.headers.get("Content-Type", "").lower():
                    raise ResearchSourceUnavailable("Source returned a non-JSON content type")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as exc:
            if not_found_is_none and exc.code == 404:
                return None
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise ResearchSourceUnavailable(f"Public source HTTP error: {exc.code}") from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = float(retry_after) if retry_after is not None else 0.25 * (2 ** attempt)
            except (TypeError, ValueError):
                delay = 0.25 * (2 ** attempt)
            exc.close()
            time.sleep(min(2.0, max(0.0, delay)))
        except (URLError, TimeoutError, OSError) as exc:
            if attempt == 2:
                raise ResearchSourceUnavailable(f"Public source unavailable: {exc}") from exc
            time.sleep(0.25 * (2 ** attempt))
    if raw is None:
        raise ResearchSourceUnavailable("Public source did not return a response")
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ResearchSourceUnavailable("Public source response exceeded 2 MB")
    try:
        return json.loads(raw.decode("utf-8"), parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResearchSourceUnavailable("Public source returned invalid JSON") from exc


def _finite_nonnegative(value, field: str, *, integer: bool = False):
    # JSON booleans are numeric subclasses in Python; accepting true as 1.0
    # would silently turn malformed provider data into a plausible metric.
    if isinstance(value, bool) or value is None:
        raise ResearchSourceUnavailable(f"Invalid numeric field: {field}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ResearchSourceUnavailable(f"Invalid numeric field: {field}") from exc
    if not result.is_finite() or result < 0 or (integer and result != result.to_integral_value()):
        raise ResearchSourceUnavailable(f"Invalid numeric field: {field}")
    return int(result) if integer else result


class SourcifyContractLookup:
    """Look up a single EVM contract in Sourcify's verified-contract registry.

    A 404 is returned as NOT_FOUND_IN_REGISTRY, never as proof of fraud or an
    invalid contract. Only a successful lookup establishes registry presence.
    """

    name = "Sourcify verified contract registry"
    source_reliability = 0.95

    def __init__(self, fetch_json=_read_json):
        self._fetch_json = fetch_json

    def lookup(self, chain_id: str, address: str) -> dict:
        if not isinstance(chain_id, str) or not _CHAIN_ID.fullmatch(chain_id):
            raise ValueError("chain_id must be a positive numeric EVM chain ID")
        if not isinstance(address, str) or not _EVM_ADDRESS.fullmatch(address):
            raise ValueError("address must be a 20-byte 0x-prefixed EVM address")
        url = f"{SOURCIFY_BASE}/v2/contract/{chain_id}/{quote(address, safe='')}"
        # The default transport maps a 404 to None. Injected transports can
        # model that response by returning None as well.
        try:
            payload = self._fetch_json(url, not_found_is_none=True)
        except TypeError:
            payload = self._fetch_json(url)
        observed_at = datetime.now(timezone.utc).isoformat()
        if payload is None:
            return {
                "source_name": self.name,
                "source_reliability": self.source_reliability,
                "chain_id": chain_id,
                "contract_address": address,
                "status": "NOT_FOUND_IN_REGISTRY",
                "verified": False,
                "is_definitive_invalidity": False,
                "observed_at": observed_at,
                "source_url": url,
                "interpretation": (
                    "No Sourcify record was found. This is not proof that the "
                    "contract is invalid, fraudulent, or undeployed."
                ),
            }
        if not isinstance(payload, dict) or not payload:
            raise ResearchSourceUnavailable("Unexpected Sourcify contract response")
        match = payload.get("match")
        if match is not None and not isinstance(match, str):
            raise ResearchSourceUnavailable("Unexpected Sourcify match field")
        return {
            "source_name": self.name,
            "source_reliability": self.source_reliability,
            "chain_id": chain_id,
            "contract_address": address,
            "status": "VERIFIED_IN_SOURCIFY",
            "verified": True,
            "match": match,
            "contract_name": payload.get("name") or payload.get("contractName"),
            "observed_at": observed_at,
            "source_url": url,
            "interpretation": (
                "The address has a Sourcify verification record. This verifies "
                "source/bytecode correspondence according to the returned match "
                "type; it does not prove company ownership or legitimacy."
            ),
        }


class DexScreenerTokenPairs:
    """Fetch DEX pair observations for one exact chain/token address."""

    name = "DEX Screener token-pair market data"
    source_reliability = 0.85

    def __init__(self, fetch_json=_read_json, *, cache_ttl_seconds: float = 15.0, cache_max_entries: int = 256):
        self._fetch_json = _TTLJsonCache(fetch_json, ttl_seconds=cache_ttl_seconds, max_entries=cache_max_entries)

    def fetch_pairs(self, chain_id: str, token_address: str) -> dict:
        if not isinstance(chain_id, str) or not _CHAIN_SLUG.fullmatch(chain_id):
            raise ValueError("chain_id must be a documented lowercase chain slug")
        if not isinstance(token_address, str) or not (
            _TOKEN_ADDRESS.fullmatch(token_address)
            or _MOVE_TYPE_IDENTIFIER.fullmatch(token_address)
        ):
            raise ValueError("token_address must be an exact address-like identifier")
        url = (
            f"{DEXSCREENER_BASE}/token-pairs/v1/"
            f"{quote(chain_id, safe='')}/{quote(token_address, safe='')}"
        )
        payload, source_retrieved_at = self._fetch_json.fetch_with_metadata(url)
        if not isinstance(payload, list):
            raise ResearchSourceUnavailable("Unexpected DEX Screener token-pairs response")

        pairs = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            # Treat the provider response as untrusted: only retain a pair
            # whose chain and base/quote asset identity match the request.
            if item.get("chainId") != chain_id:
                continue
            base = item.get("baseToken") if isinstance(item.get("baseToken"), dict) else {}
            quote_token = item.get("quoteToken") if isinstance(item.get("quoteToken"), dict) else {}
            requested = token_address.lower() if chain_id in {
                "ethereum", "bsc", "base", "arbitrum", "polygon", "avalanche", "optimism"
            } else token_address
            base_address = str(base.get("address", ""))
            quote_address = str(quote_token.get("address", ""))
            if chain_id in {
                "ethereum", "bsc", "base", "arbitrum", "polygon", "avalanche", "optimism"
            }:
                matched_addresses = {base_address.lower(), quote_address.lower()}
            else:
                # Solana public keys and several non-EVM asset identifiers are
                # case-sensitive. Lowercasing can conflate distinct assets.
                matched_addresses = {base_address, quote_address}
            if requested not in matched_addresses:
                continue
            # Provider payloads are untrusted and nested objects may be
            # absent or malformed. Missing/malformed containers mean unknown
            # metrics, not a request failure or fabricated zero.
            liquidity = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
            volume = item.get("volume") if isinstance(item.get("volume"), dict) else {}
            txns = item.get("txns") if isinstance(item.get("txns"), dict) else {}
            h24_txns = txns.get("h24") if isinstance(txns.get("h24"), dict) else {}
            dex_id = item.get("dexId")
            pair_address = item.get("pairAddress")
            created_at = item.get("pairCreatedAt")
            info = item.get("info") if isinstance(item.get("info"), dict) else {}
            project_links = []
            for website in info.get("websites") or []:
                if not isinstance(website, dict):
                    continue
                website_url = _safe_public_https_url(website.get("url"))
                if website_url:
                    project_links.append({"type": "web", "url": website_url})
            for social in info.get("socials") or []:
                if not isinstance(social, dict):
                    continue
                platform = social.get("platform")
                handle = social.get("handle")
                if isinstance(platform, str) and isinstance(handle, str) and platform.strip() and handle.strip():
                    project_links.append({
                        "type": platform.strip().casefold()[:40],
                        "handle": handle.strip()[:200],
                    })
            pairs.append({
                "chain_id": item.get("chainId"),
                "dex_id": dex_id[:80] if isinstance(dex_id, str) else None,
                "pair_address": (
                    pair_address[:256]
                    if isinstance(pair_address, str) and pair_address
                    else None
                ),
                # Provider response URLs are untrusted metadata. Never persist
                # arbitrary schemes, embedded credentials or nonstandard ports.
                "pair_url": _safe_public_https_url(item.get("url")) or url,
                "base_token": item.get("baseToken"),
                "quote_token": item.get("quoteToken"),
                "price_usd": (
                    _finite_nonnegative(item["priceUsd"], "priceUsd")
                    if item.get("priceUsd") is not None else None
                ),
                "liquidity_usd": (
                    _finite_nonnegative(liquidity["usd"], "liquidity.usd")
                    if liquidity.get("usd") is not None else None
                ),
                "volume_24h_usd": (
                    _finite_nonnegative(volume["h24"], "volume.h24")
                    if volume.get("h24") is not None else None
                ),
                "buys_24h": (
                    _finite_nonnegative(h24_txns["buys"], "txns.h24.buys", integer=True)
                    if h24_txns.get("buys") is not None else None
                ),
                "sells_24h": (
                    _finite_nonnegative(h24_txns["sells"], "txns.h24.sells", integer=True)
                    if h24_txns.get("sells") is not None else None
                ),
                "pair_created_at_ms": (created_at if isinstance(created_at, int) and not isinstance(created_at, bool) and created_at > 0 else None),
                "project_links": project_links[:30],
            })
        pairs.sort(
            key=lambda pair: pair["liquidity_usd"] if pair["liquidity_usd"] is not None else -1,
            reverse=True,
        )
        return {
            "source_name": self.name,
            "source_reliability": self.source_reliability,
            "chain_id": chain_id,
            "token_address": token_address,
            "observed_at": source_retrieved_at,
            "source_url": url,
            "pair_count": len(pairs),
            "pairs": pairs,
            "qualification_warning": (
                "DEX pair data describes public pools for the supplied token address. "
                "It does not prove the token belongs to a candidate company, establish "
                "centralized-exchange activity, or establish that a company is a market maker."
            ),
            "aggregation_warning": (
                "Pool liquidity and volume are reported per pair. Do not sum across "
                "pools without deduplication and quote-asset normalization."
            ),
        }


def _safe_public_https_url(value: object) -> str | None:
    """Keep only credential-free HTTPS links in untrusted discovery metadata."""
    if not isinstance(value, str) or len(value) > 2048:
        return None
    from urllib.parse import urlparse
    try:
        parsed = urlparse(value)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password
                or parsed.port not in (None, 443)):
            return None
        return value
    except ValueError:
        return None


class DexScreenerTokenDiscovery:
    """Discover recently profiled/boosted tokens for an explicit chain allowlist.

    This is signal-based discovery, not a complete token directory. A returned
    profile/boost is only a candidate identifier and must be independently
    verified before project attribution or commercial qualification.
    """

    name = "DEX Screener latest token profiles and boosts"
    source_reliability = 0.75
    ENDPOINTS = {
        "profiles": f"{DEXSCREENER_BASE}/token-profiles/latest/v1",
        "latest_boosts": f"{DEXSCREENER_BASE}/token-boosts/latest/v1",
        "top_boosts": f"{DEXSCREENER_BASE}/token-boosts/top/v1",
    }

    def __init__(self, fetch_json=_read_json, *, cache_ttl_seconds: float = 15.0, cache_max_entries: int = 256):
        self._fetch_json = _TTLJsonCache(fetch_json, ttl_seconds=cache_ttl_seconds, max_entries=cache_max_entries)

    def discover(self, chain_slugs: list[str], *, include_boosts: bool = True) -> dict:
        if not isinstance(chain_slugs, list) or not chain_slugs:
            raise ValueError("chain_slugs must be a non-empty explicit allowlist")
        if any(not isinstance(slug, str) or not _CHAIN_SLUG.fullmatch(slug) for slug in chain_slugs):
            raise ValueError("every chain slug must be a documented lowercase identifier")
        allowed = set(chain_slugs)
        endpoint_names = ["profiles"]
        if include_boosts:
            endpoint_names.extend(("latest_boosts", "top_boosts"))

        records: dict[tuple[str, str], dict] = {}
        sources = []
        for endpoint_name in endpoint_names:
            url = self.ENDPOINTS[endpoint_name]
            payload, source_retrieved_at = self._fetch_json.fetch_with_metadata(url)
            if not isinstance(payload, list):
                raise ResearchSourceUnavailable(
                    f"Unexpected DEX Screener {endpoint_name} response"
                )
            sources.append(url)
            for item in payload:
                if not isinstance(item, dict):
                    continue
                chain = item.get("chainId")
                address = item.get("tokenAddress")
                if chain not in allowed or not isinstance(address, str) or not _TOKEN_ADDRESS.fullmatch(address):
                    continue
                evm_chains = {"ethereum", "bsc", "base", "arbitrum", "polygon",
                              "avalanche", "optimism"}
                if chain in evm_chains and not _EVM_ADDRESS.fullmatch(address):
                    continue
                if chain in {"sui", "aptos"} and not _MOVE_TYPE_IDENTIFIER.fullmatch(address):
                    continue
                # EVM hex addresses are case-insensitive; Solana and other
                # non-EVM asset identifiers must retain their exact spelling.
                normalized_address = address.lower() if chain in evm_chains else address
                key = (chain, normalized_address)
                candidate_url = _safe_public_https_url(item.get("url"))
                safe_links = []
                raw_links = item.get("links")
                if isinstance(raw_links, list):
                    for link in raw_links[:20]:
                        if not isinstance(link, dict):
                            continue
                        safe_url = _safe_public_https_url(link.get("url"))
                        if safe_url:
                            safe_links.append({
                                "type": str(link.get("type", ""))[:40],
                                "label": str(link.get("label", ""))[:120],
                                "url": safe_url,
                            })
                row = records.setdefault(key, {
                    "chain_id": chain,
                    "token_address": address,
                    "url": candidate_url,
                    "icon": _safe_public_https_url(item.get("icon")),
                    "description": item.get("description")[:2000] if isinstance(item.get("description"), str) else None,
                    "links": safe_links,
                    "discovery_signals": [],
                    "signal_sources": {},
                    "discovery_signal_interpretation": "PROMOTIONAL_OR_PROFILE_VISIBILITY_ONLY",
                    "qualification_status": "REVIEW_REQUIRED",
                })
                if endpoint_name not in row["discovery_signals"]:
                    row["discovery_signals"].append(endpoint_name)
                row["signal_sources"][endpoint_name] = {
                    "source_url": url,
                    "observed_at": source_retrieved_at,
                }
                if candidate_url:
                    row["url"] = candidate_url
                if isinstance(item.get("description"), str) and item["description"]:
                    row["description"] = item["description"][:2000]
                if safe_links:
                    row["links"] = safe_links
        return {
            "source_name": self.name,
            "source_reliability": self.source_reliability,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "source_urls": sources,
            "requested_chain_slugs": sorted(allowed),
            "candidate_count": len(records),
            "candidates": list(records.values()),
            "coverage_warning": (
                "Discovery covers only tokens appearing in latest public profiles/boosts. "
                "It is not exhaustive and can be promotion-biased. A missing token is not "
                "evidence of no market. Verify chain/address, pair data, project identity "
                "and official ownership independently."
            ),
        }
