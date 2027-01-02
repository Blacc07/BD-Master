from datetime import datetime, timedelta, timezone

import pytest

TOKEN = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

from bd_master.sources.dex_screener_market_provider import (
    CHAIN_SLUGS, DexScreenerMarketDataProvider,
)


class FakePairs:
    def __init__(self):
        self.calls = []

    def fetch_pairs(self, chain_id, token_address):
        self.calls.append((chain_id, token_address))
        return {
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "pairs": [{
                "chain_id": "ethereum",
                "base_token": {"address": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
                "quote_token": {"address": "0xquote"},
                "pair_address": "0xpool",
                "dex_id": "uniswap",
                "price_usd": 2.5,
                "liquidity_usd": 10000.0,
                "volume_24h_usd": 4000.0,
                "buys_24h": 40,
                "sells_24h": 35,
                "info": {
                    "websites": [{"url": "https://project.example"}],
                    "socials": [{"platform": "twitter", "handle": "@project"}],
                },
            }, {
                "chain_id": "ethereum",
                "base_token": {"address": "0xquote"},
                "quote_token": {"address": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
                "pair_address": "0xpool2",
                "dex_id": "sushiswap",
                "price_usd": None,
                "liquidity_usd": None,
                "volume_24h_usd": None,
                "buys_24h": None,
                "sells_24h": None,
                "info": {"websites": [{"url": "https://wrong-token.example"}]},
            }],
        }


def test_provider_normalizes_pair_metrics_and_preserves_provenance():
    source = FakePairs()
    provider = DexScreenerMarketDataProvider(source)
    rows = provider.fetch_observations("eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    assert source.calls == [("ethereum", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")]
    assert len(rows) == 10
    assert rows[0].network_id == "eip155:1"
    assert rows[0].asset_identifier == "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    assert rows[0].venue_id == "dex:uniswap:0xpool"
    assert rows[0].metric_name == "dex_price_usd"
    assert rows[0].value == 2.5
    assert rows[0].provider_id == "dexscreener"
    assert rows[0].source_url.startswith("https://")
    assert rows[0].verification_status == "UNVERIFIED"
    links = provider.link_metadata_by_asset[("eip155:1", TOKEN)]
    assert links["source_url"] == "https://api.dexscreener.com/token-pairs/v1/ethereum/" + TOKEN
    assert {item["type"] for item in links["links"]} >= {"website", "twitter"}
    assert "https://wrong-token.example" not in {item.get("url") for item in links["links"]}
    assert all(item["review_status"] == "UNREVIEWED" for item in links["links"])
    price = next(row for row in rows if row.metric_name == "dex_price_usd")
    volume = next(row for row in rows if row.metric_name == "dex_volume_24h_usd")
    volume_start = datetime.fromisoformat(volume.period_start)
    volume_end = datetime.fromisoformat(volume.period_end)
    assert price.period_start == price.period_end
    assert volume_end - volume_start == timedelta(hours=24)


def test_provider_marks_missing_metrics_unavailable_not_zero():
    rows = DexScreenerMarketDataProvider(FakePairs()).fetch_observations(
        "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    missing_pair_rows = rows[5:]
    assert all(row.value is None for row in missing_pair_rows)
    assert all(row.verification_status == "UNAVAILABLE" for row in missing_pair_rows)


def test_provider_rejects_networks_outside_initial_allowlist():
    import pytest
    provider = DexScreenerMarketDataProvider(FakePairs())
    with pytest.raises(ValueError, match="not in the initial DEX allowlist"):
        provider.fetch_observations("bitcoin", "asset")


def test_dex_provider_allowlist_covers_all_thirteen_initial_networks():
    assert set(CHAIN_SLUGS) == {
        "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
        "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
        "eip155:10", "hyperliquid",
    }


def test_dex_provider_snapshot_round_trips_through_real_sqlite_repository(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.research.market_snapshot_collector import (
        SnapshotRequest, collect_market_snapshots,
    )

    repository = SQLiteRepository(tmp_path / "market.sqlite")
    with repository._connect() as connection:
        provider_row = connection.execute(
            "SELECT commercial_use_status FROM data_providers WHERE provider_id='dexscreener'"
        ).fetchone()
        endpoint_row = connection.execute(
            "SELECT endpoint_status FROM provider_endpoints WHERE endpoint_id='dexscreener.token-pairs.v1'"
        ).fetchone()
    assert provider_row["commercial_use_status"] == "REVIEW_REQUIRED"
    assert endpoint_row["endpoint_status"] == "REVIEW_REQUIRED"
    provider = DexScreenerMarketDataProvider(FakePairs())
    result = collect_market_snapshots(repository, [provider], [
        SnapshotRequest("dexscreener", "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    ])
    assert result.collected_count == 10
    assert len(result.saved_observation_ids) == 10
    persisted = repository.list_market_observations(
        network_id="eip155:1", asset_identifier="0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    assert len(persisted) == 10
    assert {row["provider_id"] for row in persisted} == {"dexscreener"}
    assert {row["freshness_status"] for row in persisted} == {"FRESH"}
    assert "UNAVAILABLE" in {row["verification_status"] for row in persisted}
    assert "UNVERIFIED" in {row["verification_status"] for row in persisted}


def test_provider_registry_seed_is_idempotent_and_preserves_reviewed_status(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    database = tmp_path / "registry.sqlite"
    repository = SQLiteRepository(database)
    with repository._connect() as connection:
        connection.execute(
            """UPDATE data_providers SET commercial_use_status='RESTRICTED',
               reviewed_at='2026-12-29T00:00:00+00:00'
               WHERE provider_id='dexscreener'"""
        )
    reopened = SQLiteRepository(database)
    with reopened._connect() as connection:
        row = connection.execute(
            "SELECT commercial_use_status,reviewed_at FROM data_providers WHERE provider_id='dexscreener'"
        ).fetchone()
    assert row["commercial_use_status"] == "RESTRICTED"
    assert row["reviewed_at"] == "2026-12-29T00:00:00+00:00"


def test_provider_discards_pairs_with_wrong_chain_or_token_identity():
    class UntrustedPairs:
        def fetch_pairs(self, chain_id, token_address):
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "pairs": [
                    {"chain_id": "base", "base_token": {"address": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
                     "quote_token": {"address": "0xquote"}, "pair_address": "0xwrongchain",
                     "dex_id": "uniswap", "price_usd": 1},
                    {"chain_id": "ethereum", "base_token": {"address": "0xother"},
                     "quote_token": {"address": "0xquote"}, "pair_address": "0xwrongtoken",
                     "dex_id": "uniswap", "price_usd": 1},
                ],
            }
    rows = DexScreenerMarketDataProvider(UntrustedPairs()).fetch_observations(
        "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    assert rows == []


def test_provider_rejects_malformed_source_metadata():
    import pytest

    class MalformedPairs:
        def fetch_pairs(self, chain_id, token_address):
            return {"observed_at": None, "source_url": "http://insecure.example",
                    "pairs": []}
    with pytest.raises(ValueError, match="observation timestamp"):
        DexScreenerMarketDataProvider(MalformedPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


def test_all_thirteen_canonical_network_ids_resolve_to_expected_provider_slugs():
    expected = {
        "eip155:1": "ethereum", "solana": "solana", "eip155:56": "bsc",
        "eip155:8453": "base", "eip155:42161": "arbitrum",
        "eip155:137": "polygon", "tron": "tron",
        "eip155:43114": "avalanche", "ton": "ton", "sui": "sui",
        "aptos": "aptos", "eip155:10": "optimism",
        "hyperliquid": "hyperliquid",
    }
    assert CHAIN_SLUGS == expected


def test_optional_cex_provider_registry_is_seeded_without_commercial_approval(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repository = SQLiteRepository(tmp_path / "providers.sqlite")
    with repository._connect() as connection:
        providers = connection.execute(
            "SELECT provider_id,commercial_use_status,terms_url FROM data_providers "
            "WHERE provider_category='CEX' ORDER BY provider_id"
        ).fetchall()
        endpoints = connection.execute(
            "SELECT provider_id,endpoint_status FROM provider_endpoints "
            "WHERE data_category='CEX' ORDER BY provider_id"
        ).fetchall()
    assert {row["provider_id"] for row in providers} == {
        "coinbase-exchange-public", "kraken-public-spot", "binance-public-spot"
    }
    assert all(row["commercial_use_status"] == "REVIEW_REQUIRED" for row in providers)
    assert all(row["terms_url"] is None for row in providers)
    assert len(endpoints) == 3
    assert all(row["endpoint_status"] == "REVIEW_REQUIRED" for row in endpoints)


def test_provider_preserves_case_sensitive_non_evm_token_identity():
    class CaseSensitivePairs:
        def fetch_pairs(self, chain_id, token_address):
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/solana/example",
                "pairs": [
                    {"chain_id": "solana", "base_token": {"address": token_address.swapcase()},
                     "quote_token": {"address": "USDC"}, "pair_address": "wrong",
                     "dex_id": "test", "price_usd": 999},
                    {"chain_id": "solana", "base_token": {"address": token_address},
                     "quote_token": {"address": "USDC"}, "pair_address": "valid",
                     "dex_id": "test", "price_usd": 1},
                ],
            }
    mint = "So11111111111111111111111111111111111111112"
    rows = DexScreenerMarketDataProvider(CaseSensitivePairs()).fetch_observations(
        "solana", mint
    )
    assert rows
    assert {row.venue_id for row in rows} == {"dex:test:valid"}


def test_provider_rejects_naive_observation_timestamp():
    import pytest

    class NaiveTimestampPairs(FakePairs):
        def fetch_pairs(self, chain_id, token_address):
            result = super().fetch_pairs(chain_id, token_address)
            result["observed_at"] = "2026-12-29T12:00:00"
            return result

    with pytest.raises(ValueError, match="must include a timezone"):
        DexScreenerMarketDataProvider(NaiveTimestampPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


def test_provider_rejects_source_url_with_embedded_credentials():
    import pytest

    class CredentialUrlPairs(FakePairs):
        def fetch_pairs(self, chain_id, token_address):
            result = super().fetch_pairs(chain_id, token_address)
            result["source_url"] = "https://user:secret@api.dexscreener.com/data"
            return result

    with pytest.raises(ValueError, match="without credentials"):
        DexScreenerMarketDataProvider(CredentialUrlPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


@pytest.mark.parametrize("invalid_metric", [-1, True, float("inf"), float("nan"), "100"])
def test_provider_rejects_invalid_market_metric_values(invalid_metric):
    import pytest

    class InvalidMetricPairs(FakePairs):
        def fetch_pairs(self, chain_id, token_address):
            result = super().fetch_pairs(chain_id, token_address)
            result["pairs"][0]["liquidity_usd"] = invalid_metric
            return result

    with pytest.raises(ValueError, match="invalid non-negative metric"):
        DexScreenerMarketDataProvider(InvalidMetricPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


def test_provider_rejects_fractional_transaction_counts():
    import pytest

    class FractionalCountPairs(FakePairs):
        def fetch_pairs(self, chain_id, token_address):
            result = super().fetch_pairs(chain_id, token_address)
            result["pairs"][0]["buys_24h"] = 1.5
            return result

    with pytest.raises(ValueError, match="must be an integer"):
        DexScreenerMarketDataProvider(FractionalCountPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


def test_provider_rejects_untrusted_source_host_even_when_https():
    class ForeignHostPairs(FakePairs):
        def fetch_pairs(self, chain_id, token_address):
            result = super().fetch_pairs(chain_id, token_address)
            result["source_url"] = "https://api.example.test/forged-dex-data"
            return result

    with pytest.raises(ValueError, match="official HTTPS API host"):
        DexScreenerMarketDataProvider(ForeignHostPairs()).fetch_observations(
            "eip155:1", "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )


@pytest.mark.parametrize(
    "network_id, asset_identifier",
    [
        ("eip155:1", "0xabc"),
        ("solana", "not-a-solana-mint"),
        ("tron", "T-not-a-tron-address"),
        ("sui", "0x2::bad"),
        ("aptos", "0x1::aptos_coin"),
    ],
)
def test_provider_rejects_malformed_chain_specific_asset_before_source_call(
    network_id, asset_identifier
):
    source = FakePairs()
    with pytest.raises(ValueError, match="asset_identifier is malformed"):
        DexScreenerMarketDataProvider(source).fetch_observations(
            network_id, asset_identifier
        )
    assert source.calls == []


def test_provider_accepts_valid_move_type_identifiers_for_sui_and_aptos():
    class EmptyPairs:
        def __init__(self):
            self.calls = []
        def fetch_pairs(self, chain_id, token_address):
            self.calls.append((chain_id, token_address))
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": f"https://api.dexscreener.com/token-pairs/v1/{chain_id}/asset",
                "pairs": [],
            }

    for network_id, asset, slug in [
        ("sui", "0x2::sui::SUI", "sui"),
        ("aptos", "0x1::aptos_coin::AptosCoin", "aptos"),
    ]:
        source = EmptyPairs()
        assert DexScreenerMarketDataProvider(source).fetch_observations(
            network_id, asset
        ) == []
        assert source.calls == [(slug, asset)]


def test_provider_accepts_aptos_fungible_asset_metadata_object_address():
    source = FakePairs()
    metadata_address = "0x" + "a" * 64
    assert DexScreenerMarketDataProvider(source).fetch_observations(
        "aptos", metadata_address
    ) == []
    assert source.calls == [("aptos", metadata_address)]



def test_discovery_chain_slugs_normalize_to_repository_network_ids():
    from bd_master.sources.dex_screener_market_provider import canonical_network_id

    assert canonical_network_id("ethereum") == "eip155:1"
    assert canonical_network_id("bsc") == "eip155:56"
    assert canonical_network_id("base") == "eip155:8453"
    assert canonical_network_id("arbitrum") == "eip155:42161"
    assert canonical_network_id("polygon") == "eip155:137"
    assert canonical_network_id("avalanche") == "eip155:43114"
    assert canonical_network_id("optimism") == "eip155:10"
    assert canonical_network_id("solana") == "solana"


def test_provider_does_not_attach_links_from_case_variant_solana_base_token():
    class CaseVariantBasePairs:
        def fetch_pairs(self, chain_id, token_address):
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/solana/example",
                "pairs": [{
                    "chain_id": "solana",
                    "base_token": {"address": token_address.swapcase()},
                    "quote_token": {"address": token_address},
                    "pair_address": "wrong-base",
                    "dex_id": "test",
                    "price_usd": 1,
                    "info": {"websites": [{"url": "https://wrong-project.example"}]},
                }],
            }

    mint = "So11111111111111111111111111111111111111112"
    provider = DexScreenerMarketDataProvider(CaseVariantBasePairs())
    rows = provider.fetch_observations("solana", mint)
    assert rows
    assert provider.link_metadata_by_asset.get(("solana", mint)) is None
