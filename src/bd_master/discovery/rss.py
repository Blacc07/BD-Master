"""Polite, configurable RSS/Atom discovery using only Python's standard library."""
from __future__ import annotations

import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from typing import Callable
from urllib.parse import urlparse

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
        if urlparse(self.url).scheme not in {"http", "https"} or not urlparse(self.url).netloc:
            raise ValueError("Feed URL must be absolute HTTP(S)")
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


class RSSDiscoveryAdapter:
    """Fetch only explicitly configured feeds, with bounded response size and request spacing."""

    def __init__(
        self,
        feeds: tuple[RSSFeedConfig, ...] | list[RSSFeedConfig],
        fetcher: Callable[[str], bytes] | None = None,
        requests_per_second: float = 0.5,
    ):
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self.feeds = tuple(feed for feed in feeds if feed.enabled)
        self.fetcher = fetcher or self._fetch
        self.delay = 1.0 / requests_per_second

    @staticmethod
    def _fetch(url: str) -> bytes:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "BD-Master/0.1 (+https://github.com/Blacc07/BD-Master; RSS reader)"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("RSS feed exceeds 2 MB safety limit")
        return payload

    def discover(self, pipeline: Pipeline | None = None) -> list[DiscoverySignal]:
        signals: dict[str, DiscoverySignal] = {}
        for index, feed in enumerate(self.feeds):
            if pipeline is not None and feed.pipeline != pipeline:
                continue
            if index:
                time.sleep(self.delay)
            for signal in parse_feed(self.fetcher(feed.url), feed):
                signals.setdefault(signal.signal_id, signal)
        return list(signals.values())
