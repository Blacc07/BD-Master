"""Free DuckDuckGo web discovery for BD Master.

Adapted from the HTML/Lite fallback pattern in Duo-machina/ProspectFinder
(Apache-2.0). This implementation is stdlib-only, has no paid fallback, and
stores search results as unqualified discovery signals for human review.
"""
from __future__ import annotations

from dataclasses import dataclass
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from bd_master.discovery.signals import DiscoverySignal
from bd_master.models import Pipeline


HTML_ENDPOINT = "https://html.duckduckgo.com/html/"
LITE_ENDPOINT = "https://lite.duckduckgo.com/lite/"
MAX_RESPONSE_BYTES = 1_000_000
GOOGLE_NEWS_RSS_ENDPOINT = "https://news.google.com/rss/search"
MAX_QUERY_LENGTH = 500
MAX_RESULTS = 20
USER_AGENT = "BD-Master/0.1 (public prospect research; no automated outreach)"
DEFAULT_QUERIES = {
    Pipeline.MARKET_MAKING_HFT: (
        '"crypto project" "market maker" seeking OR looking for',
        'site:x.com ("market maker" OR "market making" OR "liquidity provider" OR "CEX liquidity" OR "DEX liquidity" OR "order book" OR "perpetual futures" OR "digital asset exchange" OR "low latency" OR "HFT") (seeking OR "looking for" OR RFQ OR replacing OR dissatisfied) crypto',
        'site:t.me ("market maker" OR "market making" OR "liquidity provider" OR "CEX liquidity" OR "DEX liquidity" OR "order book" OR "perpetual futures" OR "digital asset exchange" OR "low latency" OR "HFT") (seeking OR "looking for" OR RFQ OR replacing OR dissatisfied) crypto',
        '"market making partner" crypto exchange OR token',
        '"liquidity provider" crypto project partnership',
        '"CEX liquidity" OR "DEX liquidity" crypto project partner',
        '"crypto exchange" ("order book" OR "spot markets" OR "perpetual futures") liquidity expansion',
        '"digital asset exchange" ("low latency" OR "execution infrastructure" OR "market making")',
    ),
    Pipeline.CRYPTO_PAYMENTS: (
        "stablecoin payments API fintech platform merchant integration",
        'site:x.com ("stablecoin payments" OR "crypto payment gateway" OR "payment processor" OR "merchant settlement" OR "merchant acquiring" OR "payment orchestration") (integration OR seeking OR partnership OR RFQ) fintech',
        'site:t.me ("stablecoin payments" OR "crypto payment gateway" OR "payment processor" OR "merchant settlement" OR "merchant acquiring" OR "payment orchestration") (integration OR seeking OR partnership OR RFQ) fintech',
        "crypto payment processing API ecommerce marketplace",
        "payment service provider add crypto payments merchant checkout",
        "cross border payments stablecoin payout fintech platform",
        "merchant acquiring crypto payments integration payment gateway",
        "stablecoin settlement payment orchestration platform fintech",
    ),
}


class WebSearchUnavailable(RuntimeError):
    """Free search failed, with safe machine-readable diagnostics."""

    def __init__(self, message: str, *, code: str = "provider_unavailable",
                 endpoint_errors: dict[str, dict] | None = None):
        super().__init__(message)
        self.code = code
        self.endpoint_errors = endpoint_errors or {}


class SearchResults(list):
    """List-compatible search results with safe provider health metadata."""

    def __init__(self, items=(), diagnostics: dict | None = None):
        super().__init__(items)
        self.diagnostics = diagnostics or {}


class _SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = urlparse(req.full_url), urlparse(newurl)
        try:
            safe_port = target.port in (None, 443)
        except ValueError:
            safe_port = False
        if (
            target.scheme != "https"
            or not target.hostname
            or target.hostname.lower() != (original.hostname or "").lower()
            or target.username
            or target.password
            or not safe_port
        ):
            raise WebSearchUnavailable("DuckDuckGo attempted an unsafe redirect", code="unsafe_redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _DuckDuckGoResultParser(HTMLParser):
    """Extract result title, destination URL and snippet from DDG HTML/Lite pages."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self.current: dict | None = None
        self.container_depth = 0
        self.active_field: str | None = None
        self.active_text: list[str] = []

    def _finish(self):
        if self.current and self.current.get("title") and self.current.get("url"):
            self.results.append({
                "title": " ".join(self.current.get("title", "").split())[:500],
                "url": self.current["url"],
                "snippet": " ".join(self.current.get("snippet", "").split())[:2_000],
            })
        self.current = None
        self.active_field = None
        self.active_text = []
        self.container_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "div" and "result" in classes:
            if self.current is not None and self.container_depth == 0:
                self._finish()
            if self.current is None:
                self.current = {}
            self.container_depth += 1
        elif tag == "div" and self.container_depth:
            self.container_depth += 1

        if tag == "a" and ("result__a" in classes or "result-link" in classes):
            if self.current is None:
                self.current = {}
            self.current["url"] = attrs.get("href", "")
            self.active_field = "title"
            self.active_text = []
        elif tag == "a" and "result__snippet" in classes:
            if self.current is None:
                self.current = {}
            self.active_field = "snippet"
            self.active_text = []

    def handle_data(self, data):
        if self.active_field:
            self.active_text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.active_field:
            value = " ".join(" ".join(self.active_text).split())
            if self.current is not None:
                self.current[self.active_field] = value
            was_title = self.active_field == "title"
            self.active_field = None
            self.active_text = []
            if was_title and self.container_depth == 0:
                self._finish()
        elif tag == "div" and self.container_depth:
            self.container_depth -= 1
            if self.container_depth == 0:
                self._finish()


def _destination_url(href: str, endpoint: str) -> str | None:
    if not isinstance(href, str) or not href.strip():
        return None
    absolute = urljoin(endpoint, href.strip())
    parsed = urlparse(absolute)
    if (parsed.hostname or "").lower().endswith("duckduckgo.com"):
        query = parse_qs(parsed.query)
        target = (query.get("uddg") or query.get("url") or [None])[0]
        if not target:
            return None
        absolute = target
        parsed = urlparse(absolute)
    try:
        safe_port = parsed.port in (None, 443)
    except ValueError:
        safe_port = False
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or not safe_port
        or parsed.hostname.lower().endswith("duckduckgo.com")
    ):
        return None
    return urlunparse(("https", parsed.netloc.lower(), parsed.path or "/", parsed.params, parsed.query, ""))


def _validate_search_page(payload: bytes | str) -> str:
    """Reject challenge pages and unknown markup instead of reporting them as empty feeds."""
    if isinstance(payload, bytes):
        html = payload.decode("utf-8", errors="replace")
    elif isinstance(payload, str):
        html = payload
    else:
        raise WebSearchUnavailable("DuckDuckGo returned an invalid response body", code="invalid_response_body")

    lowered = html.casefold()
    challenge_markers = (
        "anomaly-modal",
        "captcha",
        "unusual traffic",
        "automated requests",
        "bots use duckduckgo",
    )
    if any(marker in lowered for marker in challenge_markers):
        raise WebSearchUnavailable("DuckDuckGo returned an anti-automation challenge", code="anti_automation_challenge")

    parser = _DuckDuckGoResultParser()
    parser.feed(html[:MAX_RESPONSE_BYTES])
    if parser.results:
        return "RESULTS"

    # A genuine empty-results page is healthy; unknown markup or an interstitial
    # must not silently masquerade as a valid zero-result search.
    empty_markers = (
        "no results",
        "no-results",
        "no result found",
    )
    if any(marker in lowered for marker in empty_markers):
        return "EMPTY"

    raise WebSearchUnavailable("DuckDuckGo returned an unrecognized search page", code="unrecognized_search_page")


def _parse_results(payload: bytes | str, endpoint: str, source: str) -> list[dict]:
    if isinstance(payload, bytes):
        html = payload.decode("utf-8", errors="replace")
    elif isinstance(payload, str):
        html = payload
    else:
        return []
    parser = _DuckDuckGoResultParser()
    parser.feed(html[:MAX_RESPONSE_BYTES])
    results = []
    seen = set()
    for item in parser.results:
        url = _destination_url(item.get("url", ""), endpoint)
        if not url or url in seen:
            continue
        seen.add(url)
        results.append({
            "title": item["title"],
            "url": url,
            "snippet": item.get("snippet", ""),
            "source": source,
        })
    return results


def _fetch_html(endpoint: str, query: str) -> bytes:
    if endpoint not in {HTML_ENDPOINT, LITE_ENDPOINT}:
        raise ValueError("Only the two fixed DuckDuckGo endpoints are allowed")
    body = urlencode({"q": query}).encode("utf-8")
    request = Request(endpoint, data=body, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Language": "en-US,en;q=0.8",
    }, method="POST")
    opener = build_opener(ProxyHandler({}), _SameHostRedirect())
    with opener.open(request, timeout=8) as response:
        content_type = response.headers.get("Content-Type", "").lower()
        if "html" not in content_type:
            raise WebSearchUnavailable("DuckDuckGo returned non-HTML content", code="non_html_response")
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise WebSearchUnavailable("DuckDuckGo response exceeded the size limit", code="response_too_large")
    return payload


def _safe_endpoint_error(exc: Exception) -> dict:
    """Classify a provider failure without recording URLs, queries, or exception text."""
    if isinstance(exc, HTTPError):
        return {
            "status": "UNAVAILABLE",
            "error_code": "http_error",
            "http_status": int(exc.code),
        }
    if isinstance(exc, ET.ParseError):
        return {"status": "UNAVAILABLE", "error_code": "invalid_xml"}
    if isinstance(exc, ValueError):
        return {"status": "UNAVAILABLE", "error_code": "invalid_response"}
    if isinstance(exc, TimeoutError):
        return {"status": "UNAVAILABLE", "error_code": "timeout"}
    if isinstance(exc, URLError):
        return {"status": "UNAVAILABLE", "error_code": "network_error"}
    if isinstance(exc, WebSearchUnavailable):
        return {"status": "UNAVAILABLE", "error_code": exc.code}
    if isinstance(exc, OSError):
        return {"status": "UNAVAILABLE", "error_code": "network_error"}
    return {"status": "UNAVAILABLE", "error_code": "unexpected_error"}


def _fetch_google_news_rss(query: str) -> tuple[bytes, str]:
    """Fetch a bounded Google News RSS search response as a free independent fallback."""
    feed_url = GOOGLE_NEWS_RSS_ENDPOINT + "?" + urlencode({
        "q": query,
        "hl": "en-US",
        "gl": "US",
        "ceid": "US:en",
    })
    request = Request(feed_url, headers={
        "User-Agent": "BD-Master/0.1 (public RSS research; no automated outreach)",
        "Accept": "application/rss+xml, application/xml, text/xml",
    })
    opener = build_opener(ProxyHandler({}), _SameHostRedirect())
    with opener.open(request, timeout=10) as response:
        content_type = response.headers.get("Content-Type", "").lower()
        if not any(kind in content_type for kind in ("xml", "rss", "atom")):
            raise WebSearchUnavailable(
                "Google News RSS returned a non-XML response",
                code="non_xml_response",
            )
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise WebSearchUnavailable(
            "Google News RSS response exceeded the size limit",
            code="response_too_large",
        )
    return payload, feed_url


def _parse_google_news_rss(payload: bytes, feed_url: str, limit: int) -> list[dict]:
    """Parse bounded RSS/Atom items and retain explicit publisher links as untrusted clues."""
    if not isinstance(payload, bytes) or len(payload) > MAX_RESPONSE_BYTES:
        raise WebSearchUnavailable(
            "Google News RSS returned an invalid or oversized response body",
            code="invalid_response_body",
        )
    try:
        xml_text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise WebSearchUnavailable(
            "Google News RSS returned invalid UTF-8 XML",
            code="invalid_xml_encoding",
        ) from exc
    if "<!DOCTYPE" in xml_text.upper() or "<!ENTITY" in xml_text.upper():
        raise WebSearchUnavailable(
            "Google News RSS contained a prohibited XML declaration",
            code="unsafe_xml",
        )
    root = ET.fromstring(xml_text)
    root_name = root.tag.rsplit("}", 1)[-1].lower()
    if root_name not in {"rss", "feed", "rdf"}:
        raise WebSearchUnavailable(
            "Google News RSS returned an unrecognized XML document",
            code="unrecognized_xml",
        )
    from bd_master.discovery.rss import _entry_link, _entry_reference_urls, _local_name, _text

    results = []
    seen = set()
    for entry in root.iter():
        if _local_name(entry.tag) not in {"item", "entry"}:
            continue
        title = ""
        summary = ""
        for child in entry:
            local = _local_name(child.tag)
            if local == "title" and not title:
                title = _text(child)
            elif local in {"description", "summary", "content"} and not summary:
                summary = _text(child)
        article_url = _destination_url(_entry_link(entry), feed_url)
        if not title or not article_url or article_url in seen:
            continue
        seen.add(article_url)
        references = _entry_reference_urls(entry, article_url)
        if references:
            summary = (summary + " Referenced publisher links: " + " ".join(references)).strip()
        results.append({
            "title": title[:500],
            "url": article_url,
            "snippet": summary[:2_000],
            "source": "Google News RSS",
            "feed_url": feed_url,
        })
        if len(results) >= limit:
            break
    return results


class DuckDuckGoSearchProvider:
    """Free DuckDuckGo search with an independent Google News RSS fallback."""

    def __init__(self, fetch_html=None, fetch_rss=None):
        self._fetch_html = fetch_html or _fetch_html
        self._fetch_rss = fetch_rss or _fetch_google_news_rss

    def search(self, query: str, limit: int = 10) -> list[dict]:
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_LENGTH:
            raise ValueError("query must contain 1–500 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
            raise ValueError("limit must be an integer from 1 to 20")

        endpoint_errors: dict[str, dict] = {}
        healthy_empty = False
        empty_provider = None
        for endpoint, source, endpoint_name in (
            (HTML_ENDPOINT, "DuckDuckGo HTML", "html"),
            (LITE_ENDPOINT, "DuckDuckGo Lite", "lite"),
        ):
            try:
                payload = self._fetch_html(endpoint, query.strip())
                _validate_search_page(payload)
                results = _parse_results(payload, endpoint, source)
                if results:
                    return SearchResults(results[:limit], {
                        "fallback_used": None,
                        "endpoint_errors": endpoint_errors,
                    })
                healthy_empty = True
                empty_provider = "duckduckgo"
            except (HTTPError, URLError, TimeoutError, OSError, WebSearchUnavailable) as exc:
                endpoint_errors[endpoint_name] = _safe_endpoint_error(exc)

        try:
            rss_payload, feed_url = self._fetch_rss(query.strip())
            rss_results = _parse_google_news_rss(rss_payload, feed_url, limit)
            if rss_results:
                return SearchResults(rss_results[:limit], {
                    "fallback_used": "google_news_rss",
                    "endpoint_errors": endpoint_errors,
                })
            healthy_empty = True
            empty_provider = "google_news_rss"
        except (HTTPError, URLError, TimeoutError, OSError, WebSearchUnavailable, ET.ParseError) as exc:
            endpoint_errors["google_news_rss"] = _safe_endpoint_error(exc)

        # A healthy endpoint returning a valid empty feed is not a provider outage.
        if healthy_empty:
            return SearchResults([], {
                "fallback_used": "google_news_rss" if empty_provider == "google_news_rss" else None,
                "empty_provider": empty_provider,
                "endpoint_errors": endpoint_errors,
            })
        codes = {item["error_code"] for item in endpoint_errors.values()}
        if "anti_automation_challenge" in codes:
            code = "anti_automation_challenge"
        elif len(codes) == 1:
            code = next(iter(codes))
        else:
            code = "all_free_search_routes_failed"
        raise WebSearchUnavailable(
            "All configured free search routes were unavailable",
            code=code,
            endpoint_errors=endpoint_errors,
        )


@dataclass(frozen=True)
class WebDiscoveryReport:
    signals: list[DiscoverySignal]
    source_status: dict[str, dict]
    query_count: int


def discover_web_signals(
    *,
    pipeline: Pipeline | None = None,
    max_results_per_query: int = 10,
    max_queries: int = 12,
    provider: DuckDuckGoSearchProvider | None = None,
    sleeper=time.sleep,
) -> WebDiscoveryReport:
    """Search for service-specific prospects and return unqualified, source-linked signals."""
    if pipeline is not None and not isinstance(pipeline, Pipeline):
        raise ValueError("pipeline must be a Pipeline value or None")
    if isinstance(max_results_per_query, bool) or not isinstance(max_results_per_query, int) or not 1 <= max_results_per_query <= MAX_RESULTS:
        raise ValueError("max_results_per_query must be between 1 and 20")
    if isinstance(max_queries, bool) or not isinstance(max_queries, int) or not 1 <= max_queries <= 12:
        raise ValueError("max_queries must be between 1 and 12")

    searcher = provider or DuckDuckGoSearchProvider()
    selected = [pipeline] if pipeline else list(DEFAULT_QUERIES)
    # When both service pipelines are selected, interleave their query sets so
    # the bounded default searches each service instead of exhausting the first
    # pipeline before the second is reached.
    jobs = []
    for query_index in range(max(len(DEFAULT_QUERIES[item]) for item in selected)):
        for item in selected:
            queries = DEFAULT_QUERIES[item]
            if query_index < len(queries):
                jobs.append((item, queries[query_index]))
                if len(jobs) >= max_queries:
                    break
        if len(jobs) >= max_queries:
            break
    now = datetime.now(timezone.utc)
    merged: dict[tuple[str, str], DiscoverySignal] = {}
    status: dict[str, dict] = {}

    for index, (target_pipeline, query) in enumerate(jobs):
        label = f"{target_pipeline.value}:{index + 1}"
        try:
            results = searcher.search(query, limit=max_results_per_query)
            status[label] = {
                "status": "OK" if results else "EMPTY",
                "records": len(results),
                **(
                    {"provider_diagnostics": results.diagnostics}
                    if getattr(results, "diagnostics", None) else {}
                ),
            }
        except Exception as exc:
            item = {"status": "UNAVAILABLE", "error": type(exc).__name__}
            if isinstance(exc, WebSearchUnavailable):
                item["error_code"] = exc.code
                if exc.endpoint_errors:
                    item["endpoint_errors"] = exc.endpoint_errors
            status[label] = item
            results = []

        query_url = HTML_ENDPOINT + "?" + urlencode({"q": query})
        for result in results:
            url = result.get("url")
            parsed = urlparse(url or "")
            if parsed.scheme != "https" or not parsed.hostname:
                continue
            title = str(result.get("title") or "").strip()[:500]
            snippet = str(result.get("snippet") or "").strip()[:2_000]
            if not title:
                continue
            terms = tuple(
                term for term in (
                    "market making", "market maker", "liquidity provider",
                    "CEX liquidity", "DEX liquidity", "crypto payments",
                    "stablecoin payments", "payment gateway", "merchant payments",
                    "payment integration", "crypto checkout", "centralized exchange",
                    "perpetual futures", "order book", "cross-border payouts",
                    "remittance", "merchant acquiring", "stablecoin settlement",
                )
                if term.casefold() in f"{title} {snippet}".casefold()
            )
            key = (target_pipeline.value, url)
            if key not in merged:
                merged[key] = DiscoverySignal(
                    pipeline=target_pipeline,
                    source_name=str(result.get("source") or "DuckDuckGo")[:100],
                    feed_url=result.get("feed_url") or query_url,
                    article_url=url,
                    title=title,
                    summary=snippet,
                    publisher=parsed.hostname.lower(),
                    published_at=None,
                    matched_terms=terms,
                    observed_at=now,
                )
            else:
                existing = merged[key]
                combined_terms = tuple(sorted(set(existing.matched_terms) | set(terms)))
                merged[key] = DiscoverySignal(
                    pipeline=existing.pipeline,
                    source_name=existing.source_name,
                    feed_url=existing.feed_url,
                    article_url=existing.article_url,
                    title=existing.title,
                    summary=existing.summary,
                    publisher=existing.publisher,
                    published_at=existing.published_at,
                    matched_terms=combined_terms,
                    observed_at=existing.observed_at,
                )
        if index + 1 < len(jobs):
            sleeper(1.25)

    return WebDiscoveryReport(
        signals=list(merged.values()),
        source_status=status,
        query_count=len(jobs),
    )
