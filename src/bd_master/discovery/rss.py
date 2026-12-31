"""Polite, configurable RSS/Atom discovery using only Python's standard library."""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from typing import Callable
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

from bd_master.discovery.signals import DiscoverySignal
from bd_master.models import Pipeline


@dataclass(frozen=True, slots=True)
class RSSFeedConfig:
    name: str
    url: str
    pipeline: Pipeline
    terms: tuple[str, ...]
    enabled: bool = True
    max_items: int = 50

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Feed name is required")
        parsed = urlparse(self.url)
        try:
            standard_port = parsed.port in (None, 443)
        except ValueError:
            standard_port = False
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or not standard_port):
            raise ValueError("Feed URL must be credential-free HTTPS on standard port 443")
        if not self.terms or any(not term.strip() for term in self.terms):
            raise ValueError("At least one non-empty matching term is required")
        if not 1 <= self.max_items <= 200:
            raise ValueError("max_items must be between 1 and 200")


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return unescape(re.sub(r"<[^>]+>", " ", "".join(element.itertext()))).strip()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, wanted: str) -> str:
    for child in element.iter():
        if _local_name(child.tag) == wanted.lower():
            value = _text(child)
            if value:
                return value
    return ""


def _entry_link(entry: ET.Element) -> str:
    for child in entry:
        if _local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href")
        if href:
            return href.strip()
        if child.text:
            return child.text.strip()
    return ""


def _entry_reference_urls(entry: ET.Element, article_url: str, *, limit: int = 5) -> tuple[str, ...]:
    """Keep a few explicit HTTPS references embedded in feed metadata.

    Publisher-linked project sites are useful discovery clues when an article
    summary omits the company's domain. They remain unverified candidates; the
    downstream domain scanner excludes the article publisher and registered
    companies, and never promotes these links into qualification evidence.
    """
    found: list[str] = []
    seen = {article_url}
    raw_candidates: list[str] = []
    for child in entry.iter():
        local = _local_name(child.tag)
        if local == "link":
            raw_candidates.append(child.attrib.get("href") or (child.text or ""))
        # RSS descriptions often contain HTML in CDATA. Extract href attributes
        # without rendering or fetching the markup.
        for fragment in child.itertext():
            raw_candidates.extend(
                match.group(1) for match in re.finditer(
                    r"""(?is)\bhref\s*=\s*["']([^"']+)["']""", fragment,
                )
            )
    for raw in raw_candidates:
        raw = raw.strip()
        if not raw or len(raw) > 2048 or raw in seen:
            continue
        parsed = urlparse(raw)
        try:
            standard_port = parsed.port in (None, 443)
        except ValueError:
            standard_port = False
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or not standard_port):
            continue
        seen.add(raw)
        found.append(raw)
        if len(found) >= limit:
            break
    return tuple(found)


def parse_feed(payload: bytes, config: RSSFeedConfig, now: datetime | None = None) -> list[DiscoverySignal]:
    """Parse RSS 2.0 or Atom entries; preserve feed/article URLs without guessing publishers."""
    root = ET.fromstring(payload)
    entries = [node for node in root.iter() if _local_name(node.tag) in {"item", "entry"}]
    observed = now or datetime.now(timezone.utc)
    results: list[DiscoverySignal] = []
    for entry in entries[:config.max_items]:
        title = _child_text(entry, "title")
        summary = _child_text(entry, "description") or _child_text(entry, "summary") or _child_text(entry, "content")
        article_url = _entry_link(entry)
        if not title or urlparse(article_url).scheme not in {"http", "https"}:
            continue
        # Preserve explicit project links as untrusted discovery clues only.
        reference_urls = _entry_reference_urls(entry, article_url)
        if reference_urls:
            reference_text = "Referenced publisher links: " + " ".join(reference_urls)
            summary = (summary + " " + reference_text).strip()[:4000]
        searchable = f"{title} {summary}".casefold()
        matched = tuple(term for term in config.terms if term.casefold() in searchable)
        if not matched:
            continue
        publisher = _child_text(entry, "source") or None
        published = _child_text(entry, "pubdate") or _child_text(entry, "published") or _child_text(entry, "updated") or None
        results.append(DiscoverySignal(
            pipeline=config.pipeline,
            source_name=config.name,
            feed_url=config.url,
            article_url=article_url,
            title=title,
            summary=summary[:4000],
            publisher=publisher,
            published_at=published,
            matched_terms=matched,
            observed_at=observed,
        ))
    return results


class _SameHostHTTPSRedirectHandler(HTTPRedirectHandler):
    """Prevent configured feeds from redirecting to another host or transport."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original = urlparse(req.full_url)
        target = urlparse(newurl)
        try:
            standard_port = target.port in (None, 443)
        except ValueError:
            standard_port = False
        if (target.scheme != "https" or not target.hostname
                or target.hostname.lower() != (original.hostname or "").lower()
                or target.username or target.password or not standard_port):
            raise ValueError(
                "RSS feed attempted an unsafe cross-host, non-HTTPS, or non-standard-port redirect"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RSSDiscoveryAdapter:
    """Fetch only explicitly configured feeds, with bounded response size and request spacing."""

    def __init__(
        self,
        feeds: tuple[RSSFeedConfig, ...] | list[RSSFeedConfig],
        fetcher: Callable[[str], bytes] | None = None,
        requests_per_second: float = 0.5,
        max_attempts: int = 3,
        backoff_seconds: float = 0.5,
        sleeper: Callable[[float], None] = time.sleep,
    ):
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 5:
            raise ValueError("max_attempts must be an integer from 1 to 5")
        if not 0 <= backoff_seconds <= 5:
            raise ValueError("backoff_seconds must be between 0 and 5 seconds")
        self.feeds = tuple(feed for feed in feeds if feed.enabled)
        self.fetcher = fetcher or self._fetch
        self.delay = 1.0 / requests_per_second
        self.max_attempts = max_attempts
        self.backoff_seconds = backoff_seconds
        self.sleeper = sleeper

    @staticmethod
    def _fetch(url: str) -> bytes:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "BD-Master/0.1 (+https://github.com/Blacc07/BD-Master; RSS reader)",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
            },
        )
        with build_opener(_SameHostHTTPSRedirectHandler()).open(request, timeout=15) as response:
            content_type = response.headers.get_content_type().lower()
            if content_type not in {
                "application/rss+xml", "application/atom+xml",
                "application/rdf+xml", "application/xml", "text/xml",
            }:
                raise ValueError(f"RSS source returned unsupported content type: {content_type}")
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("RSS feed exceeds 2 MB safety limit")
        return payload

    def _fetch_with_retry(self, url: str) -> bytes:
        """Retry only bounded transient network failures and rate/server responses."""
        retryable_http_statuses = {408, 425, 429, 500, 502, 503, 504}
        for attempt in range(self.max_attempts):
            try:
                return self.fetcher(url)
            except urllib.error.HTTPError as exc:
                if exc.code not in retryable_http_statuses or attempt + 1 >= self.max_attempts:
                    raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt + 1 >= self.max_attempts:
                    raise
            self.sleeper(min(self.backoff_seconds * (2 ** attempt), 5.0))
        raise RuntimeError("RSS retry loop exited unexpectedly")

    def discover_with_report(self, pipeline: Pipeline | None = None) -> dict:
        """Collect healthy feeds independently and report every feed's outcome.

        A successful feed with no matching entries is COMPLETED with zero signals.
        A fetch or parse failure is UNAVAILABLE and never represented as zero demand.
        Successful feeds remain usable when another configured feed is unavailable.
        """
        signals: dict[str, DiscoverySignal] = {}
        feed_reports: list[dict] = []
        selected_feeds = [
            feed for feed in self.feeds
            if pipeline is None or feed.pipeline == pipeline
        ]
        for index, feed in enumerate(selected_feeds):
            if index:
                self.sleeper(self.delay)
            try:
                parsed = parse_feed(self._fetch_with_retry(feed.url), feed)
            except Exception as exc:
                feed_reports.append({
                    "feed_name": feed.name,
                    "pipeline": feed.pipeline.value,
                    "status": "UNAVAILABLE",
                    "signal_count": None,
                    "error_type": type(exc).__name__,
                    "error": "Feed fetch or parsing failed; no demand conclusion can be drawn.",
                })
                continue
            new_count = 0
            for signal in parsed:
                if signal.signal_id not in signals:
                    signals[signal.signal_id] = signal
                    new_count += 1
            feed_reports.append({
                "feed_name": feed.name,
                "pipeline": feed.pipeline.value,
                "status": "COMPLETED",
                "signal_count": new_count,
                "error_type": None,
                "error": None,
            })
        unavailable = sum(item["status"] == "UNAVAILABLE" for item in feed_reports)
        return {
            "status": (
                "NOT_CONFIGURED" if not selected_feeds else
                "PARTIAL" if unavailable and unavailable < len(feed_reports) else
                "UNAVAILABLE" if unavailable else "COMPLETED"
            ),
            "selected_feed_count": len(selected_feeds),
            "completed_feed_count": len(feed_reports) - unavailable,
            "unavailable_feed_count": unavailable,
            "discovered_signal_count": len(signals),
            "feeds": feed_reports,
            "signals": list(signals.values()),
        }

    def discover(self, pipeline: Pipeline | None = None) -> list[DiscoverySignal]:
        """Backward-compatible fail-fast discovery interface."""
        signals: dict[str, DiscoverySignal] = {}
        selected_feeds = [
            feed for feed in self.feeds
            if pipeline is None or feed.pipeline == pipeline
        ]
        for index, feed in enumerate(selected_feeds):
            if index:
                self.sleeper(self.delay)
            for signal in parse_feed(self._fetch_with_retry(feed.url), feed):
                signals.setdefault(signal.signal_id, signal)
        return list(signals.values())
