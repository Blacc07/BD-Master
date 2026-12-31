from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace
import urllib.error
import xml.etree.ElementTree as ET

import pytest

_module = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "validate_feeds.py")
)
validate_feed = _module["validate_feed"]
validate_feeds = _module["validate_feeds"]
MAX_FEED_BYTES = _module["MAX_FEED_BYTES"]


class FakeResponse:
    def __init__(self, payload: bytes, *, status: int = 200, content_type: str = "application/rss+xml"):
        self.payload = payload
        self.status = status
        self.headers = {"Content-Type": content_type}
        self.read_limit = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit: int) -> bytes:
        self.read_limit = limit
        return self.payload[:limit]


def feed(name: str = "test feed"):
    return SimpleNamespace(
        name=name,
        url="https://feeds.example.test/rss?token=never-log-this",
        pipeline=SimpleNamespace(value="crypto_payments"),
    )


def test_validate_feed_accepts_rss_and_atom_entries_with_bounded_request():
    response = FakeResponse(
        b'<rss><channel><item><title>One</title></item></channel></rss>'
    )
    calls = []

    def opener(request, *, timeout):
        calls.append((request, timeout))
        return response

    result = validate_feed(feed(), opener=opener)

    assert result["result"] == "ok"
    assert result["entries"] == 1
    assert result["status"] == 200
    assert calls[0][1] == 20
    assert calls[0][0].get_header("User-agent").startswith("BD-Master/")
    assert response.read_limit == MAX_FEED_BYTES + 1


def test_validate_feed_accepts_valid_feed_with_zero_entries():
    result = validate_feed(
        feed(),
        opener=lambda *_args, **_kwargs: FakeResponse(b"<rss><channel /></rss>"),
    )

    assert result["result"] == "ok"
    assert result["entries"] == 0
    assert result["status"] == 200


@pytest.mark.parametrize(
    "payload,error_type,error_code",
    [
        (b"<rss><channel>", "ParseError", "invalid_xml"),
        (b"x" * (MAX_FEED_BYTES + 1), "ValueError", "response_too_large"),
    ],
)
def test_validate_feed_rejects_malformed_and_oversized_responses(payload, error_type, error_code):
    result = validate_feed(
        feed(),
        opener=lambda *_args, **_kwargs: FakeResponse(payload),
    )

    assert result["result"] == "error"
    assert result["error_type"] == error_type
    assert result["error_code"] == error_code
    assert "token=never-log-this" not in str(result)


def test_validate_feed_redacts_exception_text_that_may_contain_credentials():
    def opener(*_args, **_kwargs):
        raise RuntimeError(
            "request failed for https://user:password@feeds.example.test/rss?token=secret"
        )

    result = validate_feed(feed(), opener=opener)

    assert result == {
        "feed": "test feed",
        "pipeline": "crypto_payments",
        "result": "error",
        "error_type": "RuntimeError",
        "error_code": "unexpected_error",
    }
    assert "password" not in str(result)
    assert "token=secret" not in str(result)


def test_validate_feed_reports_safe_http_failure_category_and_status():
    def opener(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://feeds.example.test/rss?token=secret",
            429,
            "rate limited",
            hdrs=None,
            fp=None,
        )

    result = validate_feed(feed(), opener=opener)

    assert result["result"] == "error"
    assert result["error_code"] == "http_error"
    assert result["http_status"] == 429
    assert "token=secret" not in str(result)


def test_validate_feed_reports_unsafe_redirect_without_url_details():
    def opener(*_args, **_kwargs):
        raise ValueError(
            "RSS feed attempted an unsafe cross-host, non-HTTPS, or non-standard-port redirect"
        )

    result = validate_feed(feed(), opener=opener)

    assert result["error_code"] == "unsafe_redirect"
    assert "token=never-log-this" not in str(result)


def test_validate_feeds_applies_delay_between_requests_and_preserves_order():
    responses = iter(
        [
            FakeResponse(b"<rss><channel><item/></channel></rss>"),
            FakeResponse(
                b'<feed xmlns="http://www.w3.org/2005/Atom"><entry/></feed>',
                content_type="application/atom+xml",
            ),
        ]
    )
    delays = []

    results = validate_feeds(
        [feed("first"), feed("second")],
        opener=lambda *_args, **_kwargs: next(responses),
        sleeper=delays.append,
    )

    assert [item["feed"] for item in results] == ["first", "second"]
    assert all(item["result"] == "ok" for item in results)
    assert delays == [2]


def test_enabled_live_feed_configuration_excludes_google_news():
    from bd_master.discovery.config import load_feeds

    enabled = [
        item for item in load_feeds("config/sources.toml") if item.enabled
    ]

    assert enabled
    assert all(not item.name.startswith("Google News") for item in enabled)
    assert {item.name for item in enabled} >= {
        "Finextra — Trade Execution",
        "Finextra — Payments",
        "Finextra — Crypto",
    }
