from datetime import datetime, timezone
import json

import pytest

from bd_master.research.hft_market_trend import assess_hft_market_context_trend
from bd_master import __main__ as cli
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.hft_market_snapshot import collect_attributed_hft_snapshot


AS_OF = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def observation(day, *, symbol="ABCUSDT", quote_volume=1000, spread=12.0):
    observed_at = f"2026-12-{day:02d}T10:00:00+00:00"
    market = {
        "symbol": symbol,
        "observed_at": observed_at,
        "ticker_24h": {"quote_volume": quote_volume, "trade_count": 120},
        "order_book": {
            "spread_bps": spread,
            "bid_depth_quote_notional": 50000,
            "ask_depth_quote_notional": 45000,
        },
        "qualification_usable": False,
    }
    snapshot = {
        "record_type": "ATTRIBUTED_EXCHANGE_MARKET_OBSERVATION",
        "symbol": symbol,
        "symbol_attribution": {
            "status": "FRESH_REVIEWED_OFFICIAL_DOMAIN_ATTRIBUTION",
            "source_url": "https://company.example/markets",
        },
        "market_snapshot": market,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
    }
    return {
        "symbol": symbol,
        "observed_at": observed_at,
        "snapshot": snapshot,
        "review_status": "UNREVIEWED",
        "qualification_usable": 0,
    }


def test_three_distinct_days_produce_only_non_qualifying_market_context():
    result = assess_hft_market_context_trend(
        [observation(22, quote_volume=1000), observation(23, quote_volume=1200),
         observation(24, quote_volume=1400)],
        as_of=AS_OF,
    )
    assert result["status"] == "MULTI_DAY_MARKET_CONTEXT_CANDIDATE"
    assert result["observation_count"] == 3
    assert result["distinct_utc_days"] == ["2026-12-22", "2026-12-23", "2026-12-24"]
    assert result["metrics"]["quote_volume_24h"]["median"] == 1200
    assert result["metrics"]["quote_volume_24h"]["first_observation"] == 1000
    assert result["metrics"]["quote_volume_24h"]["last_observation"] == 1400
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False
    assert result["qualification_effect"] == "NONE"
    assert any("must not be summed" in item for item in result["limitations"])


def test_insufficient_days_do_not_generate_metrics():
    result = assess_hft_market_context_trend(
        [observation(23), observation(24)], as_of=AS_OF,
    )
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["metrics"] == {}


def test_repeated_snapshots_on_same_day_do_not_count_as_distinct_days():
    result = assess_hft_market_context_trend(
        [observation(23), observation(23), observation(23)], as_of=AS_OF,
    )
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["observation_count"] == 1


def test_stale_future_or_promoted_observations_are_excluded():
    stale = observation(1)
    future = observation(25)
    promoted = observation(23)
    promoted["qualification_usable"] = 1
    result = assess_hft_market_context_trend(
        [stale, future, promoted], as_of=AS_OF,
    )
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["metrics"] == {}
    assert "OUTSIDE_TREND_LOOKBACK" in result["rejected_observation_reasons"]
    assert "FUTURE_SNAPSHOT" in result["rejected_observation_reasons"]
    assert "OBSERVATION_MARKED_QUALIFICATION_USABLE" in result["rejected_observation_reasons"]


def test_mixed_symbols_are_rejected():
    with pytest.raises(ValueError, match="exactly one exchange symbol"):
        assess_hft_market_context_trend(
            [observation(23), observation(24), observation(24, symbol="XYZUSDT")],
            as_of=AS_OF,
        )


def test_invalid_numeric_market_data_is_rejected():
    item = observation(24)
    item["snapshot"]["market_snapshot"]["ticker_24h"]["quote_volume"] = float("nan")
    result = assess_hft_market_context_trend([item], as_of=AS_OF)
    assert result["observation_count"] == 0
    assert "INVALID_MARKET_METRIC" in result["rejected_observation_reasons"]


def test_naive_as_of_timestamp_is_rejected():
    with pytest.raises(ValueError, match="as_of must be timezone-aware"):
        assess_hft_market_context_trend([], as_of=datetime(2026, 12, 24, 12, 0))


def test_missing_market_payload_is_reported_without_crashing():
    item = observation(22)
    item["snapshot"].pop("market_snapshot")
    result = assess_hft_market_context_trend([item], as_of=AS_OF)
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert "MARKET_DATA_MISSING" in result["rejected_observation_reasons"]


def test_non_unreviewed_record_is_not_counted():
    item = observation(22)
    item["review_status"] = "APPROVED"
    result = assess_hft_market_context_trend([item], as_of=AS_OF)
    assert result["observation_count"] == 0
    assert "REVIEW_STATUS_NOT_CANDIDATE" in result["rejected_observation_reasons"]


def test_missing_or_unverified_symbol_attribution_is_excluded():
    item = observation(23)
    item["snapshot"]["symbol_attribution"]["status"] = "UNREVIEWED"
    result = assess_hft_market_context_trend([item], as_of=AS_OF)
    assert result["observation_count"] == 0
    assert "SYMBOL_ATTRIBUTION_NOT_VERIFIED" in result["rejected_observation_reasons"]


def test_latest_snapshot_must_be_fresh_even_when_history_is_sufficient():
    later = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    result = assess_hft_market_context_trend(
        [observation(21), observation(22), observation(23)],
        as_of=later,
    )
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["metrics"] == {}
    assert "LATEST_SNAPSHOT_STALE" in result["rejected_observation_reasons"]


def test_hft_market_trend_cli_returns_insufficient_history_for_empty_company(tmp_path, capsys):
    database = tmp_path / "hft-market-trend-cli.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Trend Example Ltd", "https://trend.example")
    repo.save_company(company)
    cli.main([
        "research", company.company_id, "--db", str(database),
        "hft-market-trend",
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["trend"]["status"] == "INSUFFICIENT_HISTORY"
    assert result["trend"]["qualification_usable"] is False


def test_saved_repository_observations_feed_the_trend_report(tmp_path):
    database = tmp_path / "hft-market-trend-integration.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Trend Example Ltd", "https://trend.example")
    repo.save_company(company)
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company.company_id, "market_making_hft", "Official markets page",
             "https://trend.example/markets", "company_exchange_symbol_attribution",
             "Our Binance spot trading symbol is ABCUSDT.", AS_OF.isoformat(), 0.95),
        )
        repo._insert_audit_outbox_event(
            connection, event_id="fixture-hft-symbol-attribution",
            event_type="pipeline_evidence.created",
            actor_issuer="https://fixture-issuer", actor_subject="fixture-reviewer",
            entity_type="company", entity_id=company.company_id,
            payload={"operation":"test.fixture","details":{"evidence_id":int(cursor.lastrowid)},
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=AS_OF.isoformat(),
        )

    class Adapter:
        def __init__(self, timestamp):
            self.timestamp = timestamp

        def fetch_snapshot(self, symbol):
            return {
                "symbol": symbol,
                "observed_at": self.timestamp,
                "ticker_24h": {"quote_volume": 1000, "trade_count": 100},
                "order_book": {
                    "spread_bps": 10,
                    "bid_depth_quote_notional": 20000,
                    "ask_depth_quote_notional": 18000,
                },
                "qualification_warning": "Exchange context is not company activity.",
            }

    for day in (22, 23, 24):
        timestamp = f"2026-12-{day:02d}T10:00:00+00:00"
        item = collect_attributed_hft_snapshot(
            repo, company.company_id, "ABCUSDT",
            adapter=Adapter(timestamp), as_of=AS_OF,
        )
        repo.save_hft_market_observation(company.company_id, item, actor="test")

    saved = repo.list_hft_market_observations(company.company_id)
    result = assess_hft_market_context_trend(saved, as_of=AS_OF)
    assert result["status"] == "MULTI_DAY_MARKET_CONTEXT_CANDIDATE"
    assert result["observation_count"] == 3
    assert result["qualification_usable"] is False


def test_conflicting_values_at_same_timestamp_are_excluded():
    first = observation(22, quote_volume=1000)
    second = observation(23, quote_volume=1200)
    third = observation(24, quote_volume=1400)
    conflicting_duplicate = observation(24, quote_volume=999999)

    result = assess_hft_market_context_trend(
        [first, second, third, conflicting_duplicate], as_of=AS_OF,
    )

    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["observation_count"] == 2
    assert result["metrics"] == {}
    assert "CONFLICTING_DUPLICATE_TIMESTAMP" in result["rejected_observation_reasons"]


def test_identical_duplicate_timestamp_is_counted_once():
    repeated = observation(24)
    result = assess_hft_market_context_trend(
        [observation(22), observation(23), repeated, observation(24)],
        as_of=AS_OF,
    )
    assert result["observation_count"] == 3
    assert result["status"] == "MULTI_DAY_MARKET_CONTEXT_CANDIDATE"
