"""Live, read-only smoke test for the configured public RSS/Atom feeds."""
from __future__ import annotations

import json
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from typing import Any

from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import _SameHostHTTPSRedirectHandler

MAX_FEED_BYTES = 2_000_000
REQUEST_TIMEOUT_SECONDS = 20
REQUEST_PAUSE_SECONDS = 2


def validate_feed(
    feed: Any,
    *,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Fetch and validate one bounded RSS/Atom feed without leaking URL details."""
    safe_opener = urllib.request.build_opener(_SameHostHTTPSRedirectHandler()).open
    open_url = opener or safe_opener
    try:
        request = urllib.request.Request(
            feed.url,
            headers={
                "User-Agent": (
                    "BD-Master/0.1 "
                    "(+https://github.com/Blacc07/BD-Master; feed health check)"
                )
            },
        )
        with open_url(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            payload = response.read(MAX_FEED_BYTES + 1)
            content_type = response.headers.get("Content-Type", "")
        if len(payload) > MAX_FEED_BYTES:
            raise ValueError("response exceeds configured size limit")
        root = ET.fromstring(payload)
        entries = sum(
            1
            for node in root.iter()
            if node.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}
        )
        if entries == 0:
            raise ValueError("valid XML contains no RSS items or Atom entries")
        return {
            "feed": feed.name,
            "pipeline": feed.pipeline.value,
            "status": status,
            "content_type": content_type,
            "entries": entries,
            "result": "ok",
        }
    except Exception as exc:
        # Exception strings from URL libraries can contain full URLs and query
        # parameters. Keep public Actions output diagnostic without echoing them.
        failure = {
            "feed": feed.name,
            "pipeline": feed.pipeline.value,
            "result": "error",
            "error_type": type(exc).__name__,
        }
        status = getattr(exc, "code", None)
        if isinstance(status, int):
            failure["http_status"] = status
        return failure


def validate_feeds(
    feeds: Iterable[Any],
    *,
    opener: Callable[..., Any] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> list[dict[str, Any]]:
    """Validate feeds sequentially with a small request delay."""
    pause = sleeper or time.sleep
    results = []
    for index, feed in enumerate(feeds):
        if index:
            pause(REQUEST_PAUSE_SECONDS)
        results.append(validate_feed(feed, opener=opener))
    return results


def main() -> int:
    feeds = [
        feed
        for feed in load_feeds("config/sources.toml")
        if feed.enabled
    ]
    results = validate_feeds(feeds)
    print(json.dumps(results, indent=2))
    failed = sum(item["result"] != "ok" for item in results)
    print(f"Validated {len(results)} enabled feeds; failures: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
