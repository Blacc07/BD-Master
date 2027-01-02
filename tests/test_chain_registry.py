from bd_master.research.chain_registry import (
    CHAIN_REGISTRY, SUPPORTED_STATUSES, get_chain, list_chains, registry_summary,
)


def test_registry_contains_full_requested_network_universe():
    expected = {
        "Bitcoin", "Ethereum", "Solana", "BNB Smart Chain", "TRON",
        "Hyperliquid", "Avalanche C-Chain", "Sui", "Aptos", "Cardano",
        "TON", "NEAR Protocol", "XRP Ledger", "Stellar", "Internet Computer",
        "Base", "Arbitrum One", "OP Mainnet", "Polygon PoS", "Starknet",
        "Linea", "Scroll", "Mantle", "Celo", "SKALE", "Stacks",
        "Polkadot", "Cosmos Hub", "Noble", "Monero", "Zcash",
        "Ethereum Classic", "Bitcoin Cash", "Dogecoin", "Tezos", "Nano", "Hedera",
    }
    assert {row.canonical_name for row in CHAIN_REGISTRY} == expected


def test_registry_has_unique_network_identifiers_and_valid_statuses():
    ids = [row.network_id for row in CHAIN_REGISTRY]
    assert len(ids) == len(set(ids))
    assert all(row.integration_status in SUPPORTED_STATUSES for row in CHAIN_REGISTRY)


def test_evm_dex_data_is_explicitly_partial_not_full_chain_support():
    for network_id in ("eip155:1", "eip155:56", "eip155:8453", "eip155:42161"):
        chain = get_chain(network_id)
        assert chain.integration_status == "PARTIALLY_SUPPORTED"
        assert "dex_pool_liquidity_usd" in chain.supported_metrics
        assert "onchain_transaction_count" not in chain.supported_metrics
        assert "no" in chain.limitations.lower()


def test_non_evm_networks_are_not_claimed_supported_without_adapters():
    for network_id in ("bitcoin", "cardano", "xrpl", "monero", "hedera"):
        chain = get_chain(network_id)
        assert chain is not None
        assert chain.integration_status == "RESEARCH_ONLY"


def test_lookup_uses_network_id_not_ticker_and_unknown_is_none():
    assert get_chain("eip155:1").canonical_name == "Ethereum"
    assert get_chain("ETH") is None
    assert get_chain("unknown") is None


def test_registry_filters_and_summary_are_consistent():
    partial = list_chains(status="PARTIALLY_SUPPORTED")
    assert partial
    assert all(row["integration_status"] == "PARTIALLY_SUPPORTED" for row in partial)
    summary = registry_summary()
    assert summary["total"] == len(CHAIN_REGISTRY)
    assert sum(summary["by_status"].values()) == summary["total"]


def test_registry_is_seeded_into_database_with_explicit_status_and_metadata(tmp_path):
    import sqlite3
    from pathlib import Path
    from bd_master.research.chain_registry import seed_chain_registry

    schema = Path(__file__).parents[1] / "src" / "bd_master" / "database" / "schema.sql"
    db = sqlite3.connect(tmp_path / "registry.sqlite3")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(schema.read_text(encoding="utf-8"))
    inserted = seed_chain_registry(db, updated_at="2026-12-29T00:00:00+00:00")
    assert inserted == len(CHAIN_REGISTRY)
    assert db.execute("SELECT COUNT(*) FROM chains").fetchone()[0] == len(CHAIN_REGISTRY)
    ethereum = db.execute(
        "SELECT integration_status, supported_metrics_json FROM chains WHERE network_id='eip155:1'"
    ).fetchone()
    assert ethereum[0] == "PARTIALLY_SUPPORTED"
    assert "dex_pool_liquidity_usd" in ethereum[1]
    # Re-seeding is idempotent: no duplicate chain records.
    seed_chain_registry(db, updated_at="2026-12-29T00:01:00+00:00")
    assert db.execute("SELECT COUNT(*) FROM chains").fetchone()[0] == len(CHAIN_REGISTRY)
    db.close()


def test_initial_priority_13_networks_are_all_explicitly_partially_supported():
    from bd_master.research.priority_chain_dex import PRIORITY_CHAIN_SLUGS

    assert len(PRIORITY_CHAIN_SLUGS) == 13
    for network_id in PRIORITY_CHAIN_SLUGS:
        assert get_chain(network_id).integration_status == "PARTIALLY_SUPPORTED"


def test_hyperliquid_registry_lists_native_perpetual_metrics_and_limits():
    chain = get_chain("hyperliquid")
    assert chain.integration_status == "PARTIALLY_SUPPORTED"
    assert "perp_mark_price" in chain.supported_metrics
    assert "perp_funding_rate" in chain.supported_metrics
    assert "perp_open_interest" in chain.supported_metrics
    assert "historical candles" in chain.limitations.lower()


def test_registry_reflects_native_hyperliquid_and_evm_adapter_metrics():
    hyper = get_chain("hyperliquid")
    assert "perp_funding_rate" in hyper.supported_metrics
    assert "perp_open_interest" in hyper.supported_metrics
    assert "perp_mark_price" in hyper.supported_metrics
    for network_id in (
        "eip155:1", "eip155:56", "eip155:8453", "eip155:42161",
        "eip155:137", "eip155:43114", "eip155:10",
    ):
        chain = get_chain(network_id)
        assert "erc20_total_supply" in chain.supported_metrics
        assert "evm_contract_bytecode_bytes" in chain.supported_metrics
        assert "evm_latest_block_number" in chain.supported_metrics


def test_solana_and_sui_registry_list_native_observation_metrics():
    solana = get_chain("solana")
    assert "solana_finalized_slot" in solana.supported_metrics
    assert "solana_token_supply" in solana.supported_metrics
    assert "transaction history" in solana.limitations.lower()
    aptos = get_chain("aptos")
    assert "aptos_coin_decimals" in aptos.supported_metrics
    assert "modern Fungible Asset" in aptos.limitations
    sui = get_chain("sui")
    assert "sui_latest_checkpoint" in sui.supported_metrics
    assert "sui_coin_total_supply" in sui.supported_metrics
    assert "transaction history" in sui.limitations.lower()


def test_registry_reflects_tron_trc20_and_ton_jetton_read_only_metadata():
    tron = get_chain("tron")
    assert "trc20_decimals" in tron.supported_metrics
    assert "trc20_total_supply_raw" in tron.supported_metrics
    assert "TRC-20 balances" in tron.limitations
    ton = get_chain("ton")
    assert "jetton_total_supply_raw" in ton.supported_metrics
    assert "jetton_mintable_flag" in ton.supported_metrics
    assert "decimals" in ton.limitations


def test_provider_chain_slug_resolves_to_canonical_network_id():
    from bd_master.research.chain_registry import resolve_network_id

    assert resolve_network_id("ethereum") == "eip155:1"
    assert resolve_network_id("Ethereum") == "eip155:1"
    assert resolve_network_id("eip155:1") == "eip155:1"
    assert resolve_network_id("not-a-chain") is None
