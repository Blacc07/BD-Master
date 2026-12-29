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
    for network_id in ("bitcoin", "solana", "cardano", "xrpl", "monero", "hedera"):
        chain = get_chain(network_id)
        assert chain is not None
        if network_id != "solana":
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
