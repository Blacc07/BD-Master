"""Bounded first-party page inspection; never crawls or qualifies automatically."""
from __future__ import annotations

import http.client
import ipaddress
import math
import json
import re
import socket
import unicodedata
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, unquote_plus, urlparse, urljoin, urldefrag
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, URLError, build_opener
from datetime import datetime, timezone


MAX_PAGE_BYTES = 1_000_000
_SECRET_TEXT_PATTERN = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|\b(?:api[\s_-]*(?:key|token)|auth[\s_-]*token|bearer[\s_-]*token|access[\s_-]*token|"
    r"refresh[\s_-]*token|client[\s_-]*secret|private[\s_-]*key|secret[\s_-]*key|"
    r"signing[\s_-]*key|credentials?|password|token|key)"
    r"\s*[:=]\s*['\"]?[^,\s'\";]{1,}"
)
def _contains_secret_material(value: str) -> bool:
    """Detect credential-like text after Unicode compatibility normalization."""
    return bool(_SECRET_TEXT_PATTERN.search(unicodedata.normalize("NFKC", value)))


def _safe_text_fragments(parts: list[str]) -> list[str]:
    """Drop fragments whose combined visible text could conceal credential syntax.

    HTMLParser treats title contents as raw text, so malformed-but-common inline
    markup can remain embedded in a title fragment. Remove bounded tag-shaped
    markup for the security check while preserving the original safe fragments.
    """
    combined = " ".join(parts)
    without_markup = re.sub(r"<[^>]{0,512}>", " ", combined)
    joined = re.sub(r"<[^>]{0,512}>", "", "".join(parts))
    if (
        _contains_secret_material(combined)
        or _contains_secret_material(without_markup)
        or _contains_secret_material(joined)
    ):
        return []
    return parts


def _normalize_secret_key(value: str) -> str:
    """Normalize compatibility Unicode and separators before credential matching."""
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"[\s_-]+", "_", normalized)


_SECRET_JSON_FIELD_NAMES = frozenset({
    "api_key", "apikey", "api_token", "apitoken", "auth_token", "authtoken",
    "bearer_token", "bearertoken", "access_token", "accesstoken",
    "refresh_token", "refreshtoken", "client_secret", "clientsecret",
    "private_key", "privatekey", "secret_key", "secretkey",
    "signing_key", "signingkey", "credential", "credentials",
    "secret", "password", "authorization", "token", "key",
})


def _jsonld_float(value: str) -> float:
    """Reject JSON numbers that overflow the finite numeric domain."""
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("JSON-LD contains a non-finite number")
    return parsed


def _reject_json_constant(value: str):
    """Reject Python json extensions NaN and Infinity, which are not JSON."""
    raise ValueError(f"JSON-LD contains a non-standard numeric constant: {value}")


def _jsonld_object_pairs(pairs):
    """Reject duplicate keys and credential material before object construction."""
    seen = set()
    seen_publication_key = False
    for key, item in pairs:
        if key in seen:
            raise ValueError("JSON-LD contains duplicate object keys")
        seen.add(key)
        # Publication extraction deliberately accepts case variants; reject
        # collisions under that same comparison rule before values are used.
        if key.casefold() == "datepublished":
            if seen_publication_key:
                raise ValueError("JSON-LD contains ambiguous publication date keys")
            seen_publication_key = True
        normalized_key = _normalize_secret_key(key)
        if normalized_key in _SECRET_JSON_FIELD_NAMES:
            raise ValueError("JSON-LD contains a credential field")
        if _contains_secret_material(key):
            raise ValueError("JSON-LD contains credential material in a field name")
        if isinstance(item, str) and _contains_secret_material(item):
            raise ValueError("JSON-LD contains credential material")
    return dict(pairs)


def _jsonld_contains_secret(value) -> bool:
    """Inspect decoded JSON-LD keys and strings with a fail-closed work bound."""
    pending = [value]
    visited = 0
    while pending:
        if visited >= 10_000:
            return True
        current = pending.pop()
        visited += 1
        if isinstance(current, dict):
            for key, item in current.items():
                normalized_key = _normalize_secret_key(key)
                if normalized_key in _SECRET_JSON_FIELD_NAMES:
                    return True
                if isinstance(item, str) and _contains_secret_material(item):
                    return True
                if isinstance(item, (dict, list)):
                    pending.append(item)
        elif isinstance(current, list):
            pending.extend(current)
        elif isinstance(current, str) and _contains_secret_material(current):
            return True
    return False


_SECRET_JSON_KEY_PATTERN = re.compile(
    r"""(?i)["']\s*(?:api[\s_-]*(?:key|token)|auth[\s_-]*token|bearer[\s_-]*token|access[\s_-]*token|"""
    r"""refresh[\s_-]*token|client[\s_-]*secret|private[\s_-]*key|secret[\s_-]*key|"""
    r"""signing[\s_-]*key|credential|credentials|secret|password|authorization|token|key)\s*["']\s*:"""
)
TIMEOUT_SECONDS = 12
USER_AGENT = "BD-Master-Research/0.1 (+https://github.com/Blacc07/BD-Master)"
_SECRET_URL_KEYS = frozenset({
    "api_key", "apikey", "api_token", "apitoken", "auth_token", "authtoken",
    "bearer_token", "bearertoken", "access_token", "accesstoken",
    "refresh_token", "refreshtoken", "client_secret", "clientsecret",
    "private_key", "privatekey", "secret_key", "secretkey",
    "signing_key", "signingkey", "credential", "credentials",
    "secret", "password", "authorization", "token", "key",
})


def _host(url: str) -> str:
    if (
        not isinstance(url, str)
        or len(url) > 4096
        or any(character.isspace() or ord(character) <= 32 or ord(character) == 127 or character == "\\" for character in url)
    ):
        raise ValueError("Research URLs must be bounded and contain no whitespace, controls, or backslashes")
    decoded_url = unquote_plus(url)
    if unquote_plus(decoded_url) != decoded_url:
        raise ValueError("Research URLs must not use excessive percent-encoding")
    if any(
        ord(character) < 32 or ord(character) == 127 or character == "\\"
        for character in decoded_url
    ):
        raise ValueError("Research URLs must not contain encoded controls or backslashes")
    if _contains_secret_material(decoded_url):
        raise ValueError("Research URLs must not contain credential material")
    parts = urlparse(url)
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("Research URLs must use the standard HTTPS port") from exc
    if port not in (None, 443):
        raise ValueError("Research URLs must use the standard HTTPS port")
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("Research URLs must be absolute HTTPS URLs without embedded credentials")
    decoded_parts = urlparse(decoded_url)
    if any(
        _normalize_secret_key(key) in _SECRET_URL_KEYS
        for component in (decoded_parts.query, decoded_parts.fragment)
        for key, _ in parse_qsl(component, keep_blank_values=True)
    ):
        raise ValueError("Research URLs must not contain credential query or fragment parameters")
    return parts.hostname.lower().rstrip(".")


def _same_site(host: str, official_host: str) -> bool:
    host = host.removeprefix("www.")
    official_host = official_host.removeprefix("www.")
    return host == official_host or host.endswith("." + official_host)


def _resolve_public_addresses(host: str) -> list[str]:
    """Resolve once and return only public addresses for the actual TCP connection."""
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Local and private network hosts are not permitted")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve research host: {host}") from exc
    if not addresses:
        raise ValueError(f"Research host did not resolve: {host}")
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise ValueError("Research host resolves to a non-public IP address")
    return sorted(addresses, key=lambda value: (ipaddress.ip_address(value).version, value))


def _assert_public_host(host: str) -> None:
    # Retained for early validation; the transport independently resolves and pins
    # the exact validated address it connects to, closing the DNS-rebinding gap.
    _resolve_public_addresses(host)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to a validated IP while preserving host TLS identity."""

    def __init__(self, host: str, pinned_ip: str, **kwargs):
        self._pinned_ip = pinned_ip
        super().__init__(host, **kwargs)

    def connect(self):
        if self._tunnel_host:
            raise OSError("HTTPS proxy tunnels are disabled for pinned research requests")
        raw_socket = socket.create_connection(
            (self._pinned_ip, self.port), self.timeout, self.source_address
        )
        self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)


class _PinnedHTTPSHandler(HTTPSHandler):
    """Resolve, validate, and connect to the same IP for every HTTPS request."""

    def https_open(self, req):
        host = _host(req.full_url)
        addresses = _resolve_public_addresses(host)
        last_error = None
        for address in addresses:
            try:
                return self.do_open(
                    lambda connection_host, **kwargs: _PinnedHTTPSConnection(
                        connection_host, address, **kwargs
                    ),
                    req,
                )
            except (OSError, TimeoutError) as exc:
                last_error = exc
        raise URLError(f"Could not connect to any validated public address for {host}: {last_error}")


class _SameSiteRedirect(HTTPRedirectHandler):
    def __init__(self, official_host: str):
        self.official_host = official_host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirect_host = _host(newurl)
        if urlparse(newurl).port not in (None, 443):
            raise ValueError("Nonstandard HTTPS ports are blocked during first-party research")
        if not _same_site(redirect_host, self.official_host):
            raise ValueError("Cross-domain redirects are blocked during first-party research")
        _assert_public_host(redirect_host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._in_title = False
        self._skip_depth = 0
        self._capture_jsonld = False
        self._jsonld_parts: list[str] = []
        self._jsonld_size = 0
        self.structured_data: list[str] = []
        self.publication_dates: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = dict(attrs)
        if tag == "meta":
            metadata_name = (
                attributes.get("property") or attributes.get("name")
                or attributes.get("itemprop") or ""
            ).strip().lower()
            if metadata_name in {
                "article:published_time", "og:article:published_time",
                "datepublished", "date_published", "pubdate",
            }:
                content = attributes.get("content")
                if (
                    isinstance(content, str) and content.strip()
                    and not _contains_secret_material(content)
                    and len(self.publication_dates) < 100
                ):
                    self.publication_dates.append(content.strip())
        if tag == "time":
            metadata_name = (attributes.get("itemprop") or "").strip().lower()
            content = attributes.get("datetime")
            if (
                (metadata_name == "datepublished" or "pubdate" in attributes)
                and isinstance(content, str) and content.strip()
                and not _contains_secret_material(content)
                and len(self.publication_dates) < 100
            ):
                self.publication_dates.append(content.strip())
        if tag == "title":
            self._in_title = True
        if tag == "script":
            self._capture_jsonld = "ld+json" in (attributes.get("type") or "").lower()
            self._jsonld_parts = []
            self._jsonld_size = 0
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        if tag == "script" and self._capture_jsonld:
            raw = "".join(self._jsonld_parts).strip()
            if raw and not _contains_secret_material(raw) and not _SECRET_JSON_KEY_PATTERN.search(raw):
                try:
                    structured = json.loads(
                        raw,
                        object_pairs_hook=_jsonld_object_pairs,
                        parse_float=_jsonld_float,
                        parse_constant=_reject_json_constant,
                    )
                except (TypeError, ValueError, RecursionError):
                    structured = None
                if structured is not None and not _jsonld_contains_secret(structured):
                    self.structured_data.append(raw[:200_000])
                    # Traverse iteratively with explicit work bounds. JSON-LD is
                    # provider-controlled page content and must not recurse deeply.
                    pending = [structured]
                    visited = 0
                    while pending and visited < 10_000 and len(self.publication_dates) < 100:
                        value = pending.pop()
                        visited += 1
                        if isinstance(value, dict):
                            for key, item in value.items():
                                if key.casefold() == "datepublished" and isinstance(item, str):
                                    self.publication_dates.append(item.strip())
                                elif isinstance(item, (dict, list)):
                                    pending.append(item)
                        elif isinstance(value, list):
                            pending.extend(
                                item for item in value if isinstance(item, (dict, list))
                            )
            self._capture_jsonld = False
            self._jsonld_parts = []
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._capture_jsonld:
            remaining = 200_000 - self._jsonld_size
            if remaining > 0:
                chunk = data[:remaining]
                self._jsonld_parts.append(chunk)
                self._jsonld_size += len(chunk)
            return
        value = " ".join(data.split())
        if not value or _contains_secret_material(value):
            return
        if self._in_title:
            self.title_parts.append(value)
        elif not self._skip_depth:
            self.text_parts.append(value)


def inspect_first_party_page(official_website: str, page_url: str, purpose: str) -> dict:
    """Fetch one explicitly supplied official page, bounded to 1 MB and same-site redirects."""
    allowed_purposes = {
        "company", "product", "institutional", "team", "leadership",
        "issuer_asset_registry", "reserve_transparency", "redemption",
        "decision_makers", "fundraising", "tokenomics",
        "market_activity", "payment_infrastructure",
        "public_contact_channels", "contact",
    }
    if purpose not in allowed_purposes:
        raise ValueError(f"purpose must be one of: {', '.join(sorted(allowed_purposes))}")
    official_host = _host(official_website)
    page_host = _host(page_url)
    if urlparse(page_url).port not in (None, 443):
        raise ValueError("Research pages must use the standard HTTPS port")
    if not _same_site(page_host, official_host):
        raise ValueError("Research page must be on the company's official website domain")
    _assert_public_host(page_host)

    request = Request(page_url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9",
    })
    opener = build_opener(ProxyHandler({}), _PinnedHTTPSHandler(), _SameSiteRedirect(official_host))
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            if urlparse(final_url).port not in (None, 443):
                raise ValueError("Final research page URL uses a nonstandard HTTPS port")
            if not _same_site(_host(final_url), official_host):
                raise ValueError("Final page URL is outside the official website domain")
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ValueError(f"Expected an HTML page, received: {content_type or 'unknown content type'}")
            raw = response.read(MAX_PAGE_BYTES + 1)
            if len(raw) > MAX_PAGE_BYTES:
                raise ValueError("Page exceeds the 1 MB research limit")
            charset = response.headers.get_content_charset() or "utf-8"
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"Could not retrieve first-party page: {exc}") from exc

    html = raw.decode(charset, errors="replace")
    parser = _TextExtractor()
    parser.feed(html)
    link_parser = _LinkExtractor()
    link_parser.feed(html)
    safe_text_parts = _safe_text_fragments(parser.text_parts)
    safe_title_parts = _safe_text_fragments(parser.title_parts)
    text = " ".join(safe_text_parts)
    published_at = None
    for candidate_date in parser.publication_dates:
        try:
            parsed_date = datetime.fromisoformat(candidate_date.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed_date.tzinfo is not None and parsed_date.utcoffset() is not None:
            published_at = parsed_date.astimezone(timezone.utc).isoformat()
            break
    return {
        "purpose": purpose,
        "source_url": final_url,
        "page_title": " ".join(safe_title_parts),
        "text": text[:20000],
        "truncated": len(text) > 20000,
        "structured_data": parser.structured_data[:20],
        "links": [
            {"href": href, "label": label}
            for href, label in link_parser.links[:200]
        ],
        "form_actions": link_parser.form_actions[:50],
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "published_at": published_at,
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
    }



class _LinkExtractor(HTMLParser):
    """Collect bounded anchor text and hrefs from one HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.form_actions: list[str] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = dict(attrs)
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        if tag == "form" and not self._skip_depth:
            action = attributes.get("action", "")
            if isinstance(action, str) and len(action) <= 2048 and not _contains_secret_material(action):
                self.form_actions.append(action.strip())
        if tag == "a" and not self._skip_depth:
            self._href = attributes.get("href")
            self._text = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "a" and self._href:
            label = " ".join(" ".join(self._text).split())[:300]
            href = self._href.strip()
            decoded_href = href
            for _ in range(3):
                decoded_href = unquote_plus(decoded_href)
            if (
                href
                and unquote_plus(decoded_href) == decoded_href
                and not _contains_secret_material(decoded_href)
                and not _contains_secret_material(label)
            ):
                self.links.append((href, label))
            self._href = None
            self._text = []
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._href is not None and not self._skip_depth:
            self._text.append(data)


_PAGE_KEYWORDS = {
    "issuer_asset_registry": (
        "token", "asset list", "supported assets", "contract address", "digital assets",
        "stablecoin", "token addresses", "asset registry",
    ),
    "reserve_transparency": (
        "transparency", "reserve", "attestation", "assurance", "audit", "monthly report",
        "proof of reserves", "reserve report",
    ),
    "redemption": (
        "redeem", "redemption", "legal", "terms", "conversion", "mint and redeem",
    ),
    "decision_makers": (
        "leadership", "executive team", "executives", "management team",
        "team", "our team", "our people", "founder", "founders",
        "board of directors", "directors", "management",
    ),
    "fundraising": (
        "funding", "investors", "backers", "fundraising", "investment",
        "venture", "funding round", "seed round", "series a", "series b",
        "grants", "capital raise",
    ),
    "tokenomics": (
        "tokenomics", "token allocation", "token distribution", "vesting",
        "token supply", "unlock schedule", "token unlock", "fully diluted",
    ),
    "market_activity": (
        "market making", "market-maker", "market maker", "liquidity provision",
        "liquidity services", "trading services", "institutional trading",
        "market operations", "exchange services", "order book",
    ),
    "payment_infrastructure": (
        "payment infrastructure", "crypto payments", "merchant payments",
        "payment api", "payment processing", "settlement", "payouts",
        "accept payments", "merchant services", "checkout",
    ),
    "public_contact_channels": (
        "contact", "get in touch", "partnerships", "business enquiries",
        "business inquiries", "sales", "sales team", "support team",
        "merchant contact", "talk to sales",
    ),
}


def discover_first_party_research_links(official_website: str, max_candidates: int = 30) -> dict:
    """Inspect one official homepage and return same-site research-page URL candidates.

    This is a one-page link index, not a crawler. Candidate URLs are not fetched,
    validated as relevant, or treated as evidence by this function.
    """
    if not isinstance(max_candidates, int) or isinstance(max_candidates, bool) or not 1 <= max_candidates <= 50:
        raise ValueError("max_candidates must be an integer from 1 to 50")
    official_host = _host(official_website)
    parsed_home = urlparse(official_website)
    if parsed_home.port not in (None, 443):
        raise ValueError("Official website must use the standard HTTPS port")
    _assert_public_host(official_host)

    request = Request(official_website, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9",
    })
    opener = build_opener(ProxyHandler({}), _PinnedHTTPSHandler(), _SameSiteRedirect(official_host))
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            if not _same_site(_host(final_url), official_host):
                raise ValueError("Final homepage URL is outside the official website domain")
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ValueError(f"Expected an HTML homepage, received: {content_type or 'unknown content type'}")
            raw = response.read(MAX_PAGE_BYTES + 1)
            if len(raw) > MAX_PAGE_BYTES:
                raise ValueError("Homepage exceeds the 1 MB research limit")
            charset = response.headers.get_content_charset() or "utf-8"
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"Could not retrieve official homepage: {exc}") from exc

    parser = _LinkExtractor()
    parser.feed(raw.decode(charset, errors="replace"))
    candidates = {key: [] for key in _PAGE_KEYWORDS}
    seen: set[str] = set()
    for href, label in parser.links:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        absolute = urldefrag(urljoin(final_url, href)).url
        try:
            host = _host(absolute)
            parsed = urlparse(absolute)
        except (ValueError, AttributeError):
            continue
        if not _same_site(host, official_host) or parsed.port not in (None, 443):
            continue
        if parsed.path.lower().endswith((".pdf", ".zip", ".png", ".jpg", ".jpeg", ".svg", ".xml")):
            continue
        normalized = absolute.rstrip("/")
        if normalized in seen:
            continue
        haystack = f"{label} {parsed.path.replace('-', ' ').replace('_', ' ')}".casefold()
        matches = []
        for category, keywords in _PAGE_KEYWORDS.items():
            score = sum(1 for keyword in keywords if keyword in haystack)
            if score:
                matches.append((score, category))
        if not matches:
            continue
        seen.add(normalized)
        for score, category in sorted(matches, reverse=True):
            candidates[category].append({
                "url": normalized,
                "link_text": label,
                "match_score": score,
                "status": "UNFETCHED_CANDIDATE",
            })
    for category in candidates:
        candidates[category] = candidates[category][:max_candidates]
    return {
        "record_type": "FIRST_PARTY_RESEARCH_LINK_DISCOVERY",
        "official_website": official_website,
        "official_host": official_host,
        "homepage_fetched": True,
        "pages_crawled": 1,
        "candidate_urls": candidates,
        "candidate_count": sum(len(items) for items in candidates.values()),
        "qualification_effect": "NONE",
        "warnings": [
            "Only links found on the one explicitly supplied official homepage are considered.",
            "Only same-site HTTPS links are returned; external links and non-HTML document extensions are excluded.",
            "Keyword matches are discovery hints, not proof that a page contains relevant or accurate evidence.",
            "Candidates remain unfetched; use inspect_first_party_page for a separate bounded fetch.",
        ],
    }



def fetch_discovered_research_pages(
    official_website: str,
    max_per_category: int = 1,
    min_match_score: int = 1,
    include_categories: list[str] | None = None,
    category_limits: dict[str, int] | None = None,
) -> dict:
    """Discover and fetch bounded same-site candidate pages.

    Per-category overrides allow decision-maker research to inspect up to three
    official team/leadership pages without increasing other research budgets.
    This remains a one-homepage index: candidate pages are never recursively
    crawled, persisted, or upgraded into qualification evidence here.
    """
    if not isinstance(max_per_category, int) or isinstance(max_per_category, bool) or not 1 <= max_per_category <= 3:
        raise ValueError("max_per_category must be an integer from 1 to 3")
    if not isinstance(min_match_score, int) or isinstance(min_match_score, bool) or not 1 <= min_match_score <= 20:
        raise ValueError("min_match_score must be an integer from 1 to 20")
    if category_limits is None:
        category_limits = {}
    if (not isinstance(category_limits, dict)
            or any(key not in _PAGE_KEYWORDS for key in category_limits)
            or any(isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 3
                   for value in category_limits.values())):
        raise ValueError("category_limits must map known categories to integer limits from 1 to 3")

    discovery = discover_first_party_research_links(official_website, max_candidates=50)
    if include_categories is not None:
        if (not isinstance(include_categories, list)
                or any(not isinstance(item, str) or item not in _PAGE_KEYWORDS for item in include_categories)):
            raise ValueError("include_categories must contain only known first-party page categories")
        categories = {
            purpose: discovery["candidate_urls"][purpose]
            for purpose in dict.fromkeys(include_categories)
        }
    else:
        categories = discovery["candidate_urls"]
    results = {}
    attempted = 0
    fetched = 0
    for purpose, candidates in categories.items():
        selected = sorted(
            (item for item in candidates if item["match_score"] >= min_match_score),
            key=lambda item: (-item["match_score"], item["url"]),
        )[:category_limits.get(purpose, max_per_category)]
        results[purpose] = []
        for candidate in selected:
            attempted += 1
            record = {
                **candidate,
                "purpose": purpose,
                "status": "FETCH_FAILED",
                "observation": None,
                "error": None,
            }
            try:
                observation = inspect_first_party_page(official_website, candidate["url"], purpose)
                observation["review_status"] = "UNREVIEWED"
                observation["qualification_effect"] = "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE"
                record["status"] = "FETCHED_UNREVIEWED"
                record["observation"] = observation
                fetched += 1
            except ValueError as exc:
                record["error"] = str(exc)
            results[purpose].append(record)

    return {
        "record_type": "FIRST_PARTY_RESEARCH_PAGE_BATCH",
        "official_website": official_website,
        "homepage_pages_crawled": 1,
        "candidate_pages_attempted": attempted,
        "candidate_pages_fetched": fetched,
        "max_per_category": max_per_category,
        "min_match_score": min_match_score,
        "included_categories": list(categories),
        "pages": results,
        "persisted": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Only the recorded official homepage is indexed; candidate pages are fetched individually.",
            "No candidate page links are followed and no recursive crawling occurs.",
            "Fetched observations remain UNREVIEWED and are not qualification evidence.",
            "Fetch failures are recorded per candidate; they do not imply the company or token is invalid.",
        ],
    }
