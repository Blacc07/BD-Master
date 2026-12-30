from datetime import datetime, timedelta, timezone

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.research.market_data import MarketObservation
from bd_master.research.cex_observations import normalize_spot_snapshot


def _repo(tmp_path):
    repository = SQLiteRepository(tmp_path / "research.sqlite")
    with repository._connect() as connection:
        connection.execute(
            """INSERT INTO data_providers(
               provider_id,provider_name,provider_category,access_model,
               commercial_use_status,notes)
               VALUES('test-cex','Test CEX','CEX','PUBLIC_NO_KEY','REVIEW_REQUIRED','fixture')"""
        )
    return repository


def _observation(*, retrieved_at=None, source_url="https://api.example.test/ticker"):
    return MarketObservation(
        network_id="eip155:1", asset_identifier="0x" + "a" * 40,
        venue_id="kraken:ETH-USD", metric_name="cex_last_price", value=2500.5,
        unit="USD_per_base", period_start=None, period_end=None,
        provider_id="test-cex", source_url=source_url,
        retrieved_at=retrieved_at or datetime.now(timezone.utc).isoformat(),
        verification_status="UNVERIFIED", methodology="test snapshot",
    )


def test_market_observations_persist_and_retain_provenance(tmp_path):
    repository = _repo(tmp_path)
    ids = repository.save_market_observations([_observation()])
    assert len(ids) == 1
    rows = repository.list_market_observations(network_id="eip155:1")
    assert rows[0]["observation_id"] == ids[0]
    assert rows[0]["asset_identifier"] == "0x" + "a" * 40
    assert rows[0]["provider_id"] == "test-cex"
    assert rows[0]["source_url"] == "https://api.example.test/ticker"
    assert rows[0]["freshness_status"] == "FRESH"
    assert rows[0]["verification_status"] == "UNVERIFIED"
    assert float(rows[0]["metric_value"]) == 2500.5


def test_old_market_observation_is_persisted_as_stale_not_discarded(tmp_path):
    repository = _repo(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    repository.save_market_observations([_observation(retrieved_at=old)])
    rows = repository.list_market_observations(metric_name="cex_last_price")
    assert rows[0]["freshness_status"] == "STALE"


def test_market_observation_rejects_unregistered_provider(tmp_path):
    repository = SQLiteRepository(tmp_path / "research.sqlite")
    with pytest.raises(Exception):
        repository.save_market_observations([_observation()])


@pytest.mark.parametrize("url", [
    "http://api.example.test/ticker",
    "https://user:secret@api.example.test/ticker",
    "https://api.example.test:444/ticker",
])
def test_market_observation_rejects_insecure_or_credentialed_source_url(tmp_path, url):
    repository = _repo(tmp_path)
    with pytest.raises(ValueError, match="HTTPS"):
        repository.save_market_observations([_observation(source_url=url)])


def test_market_observation_rejects_naive_timestamp(tmp_path):
    repository = _repo(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        repository.save_market_observations([_observation(retrieved_at="2026-12-29T12:00:00")])



def test_normalized_cex_snapshot_round_trips_through_registry_and_database(tmp_path):
    repository = _repo(tmp_path)
    snapshot = {
        "provider_id": "test-cex",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "ticker_24h": {
            "last_price": 2500.5,
            "base_volume": 123.4,
            "source_url": "https://api.example.test/ticker",
        },
        "order_book": {
            "best_bid": 2500.0, "best_ask": 2501.0, "midpoint": 2500.5,
            "spread_bps": 3.998, "best_bid_quote_notional": 12500.0,
            "best_ask_quote_notional": 15006.0,
            "source_url": "https://api.example.test/book",
        },
    }
    observations = normalize_spot_snapshot(
        snapshot, network_id="eip155:1", exchange_id="kraken",
        asset_identifier="eip155:1/erc20:0x" + "a" * 40,
        quote_currency="USD",
    )
    saved_ids = repository.save_market_observations(observations)
    persisted = repository.list_market_observations(
        network_id="eip155:1",
        asset_identifier="eip155:1/erc20:0x" + "a" * 40,
    )
    assert len(saved_ids) == 8
    assert len(persisted) == 8
    assert {row["venue_id"] for row in persisted} == {"kraken"}
    assert {row["provider_id"] for row in persisted} == {"test-cex"}
    assert all(row["freshness_status"] == "FRESH" for row in persisted)
    assert all(row["verification_status"] == "UNVERIFIED" for row in persisted)
    assert {row["source_url"] for row in persisted} == {
        "https://api.example.test/ticker", "https://api.example.test/book"
    }


@pytest.mark.parametrize(
    "period_start, period_end, message",
    [
        ("2026-12-30T12:00:00+00:00", "2026-12-29T12:00:00+00:00",
         "period_start must not be after period_end"),
        ("2026-12-29T12:00:00", "2026-12-30T12:00:00+00:00",
         "period must include a timezone"),
        (123, "2026-12-30T12:00:00+00:00",
         "period must be an ISO-8601 string"),
    ],
)
def test_database_rejects_invalid_market_measurement_periods(
    tmp_path, period_start, period_end, message
):
    repository = _repo(tmp_path)
    row = _observation()
    invalid = MarketObservation(
        network_id=row.network_id, asset_identifier=row.asset_identifier,
        venue_id=row.venue_id, metric_name=row.metric_name, value=row.value,
        unit=row.unit, period_start=period_start, period_end=period_end,
        provider_id=row.provider_id, source_url=row.source_url,
        retrieved_at=row.retrieved_at, verification_status=row.verification_status,
        methodology=row.methodology,
    )
    with pytest.raises(ValueError, match=message):
        repository.save_market_observations([invalid])
    assert repository.list_market_observations() == []


def test_dex_observation_collection_persists_real_repository_evidence_rows(tmp_path):
    from bd_master.research.priority_chain_dex import PriorityChainDexResearch

    repository = _repo(tmp_path)
    # The repository's schema migration may already seed the provider.
    # Reuse that registry row rather than inserting a duplicate display name.
    with repository._connect() as connection:
        provider = connection.execute(
            "SELECT provider_id FROM data_providers WHERE provider_id='dexscreener'"
        ).fetchone()
        if provider is None:
            connection.execute(
                """INSERT INTO data_providers(
                   provider_id,provider_name,provider_category,access_model,
                   commercial_use_status,notes)
                   VALUES('dexscreener','DEX Screener test fixture','DEX',
                          'PUBLIC_NO_KEY','REVIEW_REQUIRED','fixture')"""
            )

    class FakeDexScreener:
        def fetch_pairs(self, chain, token):
            return {
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/" + token,
                "pairs": [{
                    "dex_id": "uniswap",
                    "pair_address": "0x" + "b" * 40,
                    "pair_url": "https://dexscreener.com/ethereum/pair",
                    "liquidity_usd": 12345.0,
                    "volume_24h_usd": 6789.0,
                    "buys_24h": 23,
                    "sells_24h": 19,
                    "price_usd": 1.75,
                }],
            }

    research = PriorityChainDexResearch(adapter=FakeDexScreener())
    ids = research.persist_dex_market_observations(
        repository, "eip155:1", "0x" + "a" * 40
    )
    rows = repository.list_market_observations(
        network_id="eip155:1", asset_identifier="0x" + "a" * 40
    )
    assert len(ids) == 5
    assert len(rows) == 5
    assert {row["provider_id"] for row in rows} == {"dexscreener"}
    assert {row["venue_id"] for row in rows} == {"uniswap:0x" + "b" * 40}
    assert all(row["verification_status"] == "UNVERIFIED" for row in rows)
    assert all(row["freshness_status"] == "FRESH" for row in rows)
    assert {row["source_url"] for row in rows} == {
        "https://dexscreener.com/ethereum/pair"
    }


def test_market_observation_database_round_trip_preserves_exact_decimal_text(tmp_path):
    from decimal import Decimal
    repository = _repo(tmp_path)
    exact = Decimal(2**200) / (Decimal(10) ** 18)
    item = MarketObservation(
        network_id="eip155:1", asset_identifier="0x" + "a" * 40,
        venue_id="ethereum:token-contract", metric_name="erc20_total_supply",
        value=exact, unit="token", period_start=None, period_end=None,
        provider_id="test-cex", source_url="https://api.example.test/token",
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        verification_status="UNVERIFIED", methodology="exact uint256 fixture",
    )
    repository.save_market_observations([item])
    rows = repository.list_market_observations(metric_name="erc20_total_supply")
    assert rows[0]["metric_value"] == str(exact)
