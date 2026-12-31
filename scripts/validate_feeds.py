"""Live, read-only smoke test for the configured public RSS/Atom feeds."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from typing import Any

from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import _SameHostHTTPSRedirectHandler

MAX_FEED_BYTES = 2_000_000
REQUEST_TIMEOUT_SECONDS = 20
REQUEST_PAUSE_SECONDS = 2


def _safe_error_code(exc: Exception) -> str:
    """Return a stable diagnostic category without exposing URLs or exception text."""
    if isinstance(exc, urllib.error.HTTPError):
        return "http_error"
    if isinstance(exc, urllib.error.URLError):
        return "network_error"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ET.ParseError):
        return "invalid_xml"
    if isinstance(exc, ValueError):
        if str(exc).startswith(
            "RSS feed attempted an unsafe cross-host, non-HTTPS, or non-standard-port redirect"
        ):
            return "unsafe_redirect"
        if str(exc) == "response exceeds configured size limit":
            return "response_too_large"
        return "invalid_response"
    if isinstance(exc, OSError):
        return "network_error"
    return "unexpected_error"


def validate_feed(
    feed: Any,
    *,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Fetch and validate one bounded RSS/Atom feed without leaking URL details."""
    safe_opener = urllib.request.build_opener(_SameHostHTTPSRedirectHandler()).open
    open_url = opener or safe_opener
    status = None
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
        # A syntactically valid, reachable search feed may legitimately return
        # zero entries for a narrow query. That is healthy transport, not outage.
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
        # parameters. Emit only a stable category and safe HTTP status.
        failure = {
            "feed": feed.name,
            "pipeline": feed.pipeline.value,
            "result": "error",
            "error_type": type(exc).__name__,
            "error_code": _safe_error_code(exc),
        }
        if isinstance(status, int):
            failure["http_status"] = status
        http_status = getattr(exc, "code", None)
        if isinstance(http_status, int):
            failure["http_status"] = http_status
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


def result_exit_code(results: Iterable[dict[str, Any]], *, allow_errors: bool = False) -> int:
    """Return failure for unhealthy feeds unless the caller explicitly makes them advisory."""
    has_errors = any(item["result"] != "ok" for item in results)
    return 0 if allow_errors or not has_errors else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-feed-errors",
        action="store_true",
        help=(
            "Report feed failures but exit successfully so independent discovery "
            "smoke checks can continue. The default remains strict."
        ),
    )
    args = parser.parse_args(argv)

    feeds = [
        feed
        for feed in load_feeds("config/sources.toml")
        if feed.enabled
    ]
    results = validate_feeds(feeds)
    print(json.dumps(results, indent=2))
    failed = sum(item["result"] != "ok" for item in results)
    empty = sum(item.get("entries") == 0 for item in results)
    print(
        f"Validated {len(results)} enabled feeds; failures: {failed}; "
        f"valid feeds with zero entries: {empty}"
    )
    if failed and args.allow_feed_errors:
        print(
            "WARNING: feed health is degraded; continuing because feed validation "
            "is advisory in this smoke run."
        )
    return result_exit_code(results, allow_errors=args.allow_feed_errors)


if __name__ == "__main__":
    sys.exit(main())
