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


def test_review_transitions_and_promotion_require_review_state(tmp_path):
    repo = SQLiteRepository(tmp_path / "review.sqlite3")
    signal = sample_signal()
    repo.save_signals([signal])
    with pytest.raises(ValueError, match="IN_REVIEW"):
        repo.promote_signal(
            signal.signal_id, "Example Payments", "https://example.com",
            "https://example.com/company", "Official company page identifies the business.",
            actor="reviewer",
        )

    repo.update_signal_review(signal.signal_id, "IN_REVIEW", actor="reviewer", notes="Check company identity")
    company_id = repo.promote_signal(
        signal.signal_id, "Example Payments", "https://example.com",
        "https://www.example.com/company", "Official company page identifies the business.",
        actor="reviewer",
    )
    promoted = repo.list_signals(review_state="PROMOTED_TO_COMPANY")
    assert promoted[0]["company_id"] == company_id
    with sqlite3.connect(tmp_path / "review.sqlite3") as connection:
        company = connection.execute(
            "SELECT name,website FROM companies WHERE company_id=?", (company_id,)
        ).fetchone()
        opportunity = connection.execute(
            "SELECT status FROM opportunities WHERE company_id=?", (company_id,)
        ).fetchone()
        evidence = connection.execute(
            "SELECT source_url,claim FROM evidence WHERE company_id=?", (company_id,)
        ).fetchone()
    assert company == ("Example Payments", "https://example.com")
    assert opportunity == ("REVIEW_REQUIRED",)
    assert evidence == (
        "https://www.example.com/company",
        "company_identity_and_first_party_presence",
    )
    with pytest.raises(ValueError):
        repo.update_signal_review(signal.signal_id, "DISMISSED", actor="reviewer")


def test_promotion_rejects_third_party_or_invalid_evidence_url(tmp_path):
    repo = SQLiteRepository(tmp_path / "first-party.sqlite3")
    signal = sample_signal()
    repo.save_signals([signal])
    repo.update_signal_review(signal.signal_id, "IN_REVIEW", actor="reviewer")
    with pytest.raises(ValueError, match="company's website domain"):
        repo.promote_signal(
            signal.signal_id, "Example Payments", "https://example.com",
            "https://publisher.example/company", "Publisher profile, not first-party.",
            actor="reviewer",
        )


def test_review_transition_cannot_skip_review_or_promote_directly(tmp_path):
    repo = SQLiteRepository(tmp_path / "transitions.sqlite3")
    signal = sample_signal()
    repo.save_signals([signal])
    with pytest.raises(ValueError, match="Invalid signal review transition"):
        repo.update_signal_review(signal.signal_id, "PROMOTED_TO_COMPANY", actor="reviewer")
    repo.update_signal_review(signal.signal_id, "DISMISSED", actor="reviewer")
    repo.update_signal_review(signal.signal_id, "NEW", actor="reviewer", notes="Reopened")
