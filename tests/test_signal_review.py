from datetime import datetime, timezone
import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.rss import RSSFeedConfig
from bd_master.discovery.signals import DiscoverySignal
from bd_master.models import Pipeline


def sample_signal(article_url="https://publisher.example/story/1"):
    return DiscoverySignal(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        source_name="Payments feed",
        feed_url="https://publisher.example/rss",
        article_url=article_url,
        title="Merchant stablecoin payment infrastructure",
        summary="A publisher reports on a merchant payment product.",
        publisher="Publisher",
        published_at="2026-12-21T10:00:00Z",
        matched_terms=("merchant", "stablecoin"),
        observed_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
    )


def test_signal_persistence_is_idempotent_and_preserves_provenance(tmp_path):
    repo = SQLiteRepository(tmp_path / "signals.sqlite3")
    signal = sample_signal()
    assert repo.save_signals([signal]) == 1
    assert repo.save_signals([signal]) == 0
    rows = repo.list_signals(review_state="NEW", pipeline=Pipeline.CRYPTO_PAYMENTS.value)
    assert len(rows) == 1
    assert rows[0]["article_url"] == signal.article_url
    assert rows[0]["feed_url"] == signal.feed_url
    assert rows[0]["matched_terms"] == ["merchant", "stablecoin"]
    assert rows[0]["review_state"] == "NEW"
    assert len(repo.list_audit_events(signal.signal_id)) == 1
