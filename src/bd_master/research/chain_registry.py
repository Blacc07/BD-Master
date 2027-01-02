"""Provider-independent registry for the requested multi-chain research universe.

Registry presence is not integration evidence. Statuses describe current adapter
coverage in this repository, not provider marketing claims or theoretical support.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable


SUPPORTED_STATUSES = {
    "SUPPORTED", "PARTIALLY_SUPPORTED", "RESEARCH_ONLY",
    "NOT_INTEGRATED", "SOURCE_UNAVAILABLE",
}


@dataclass(frozen=True)
class Chain:
    network_id: str
    canonical_name: str
    group: str
    architecture: str
    native_asset: str
    explorer_url: str | None
    integration_status: str
    supported_metrics: tuple[str, ...]
    limitations: str


# Only metrics actually returned by an integrated adapter are listed. The
# existing DEX Screener adapter is address-driven and returns pair-level data;
# it does not discover token identity or provide on-chain activity.
_ROWS = (
    # Major L1
    ("bitcoin","Bitcoin","L1","UTXO","BTC","https://mempool.space","RESEARCH_ONLY",(),"No native UTXO adapter; public explorer research only."),
    ("eip155:1","Ethereum","L1","EVM","ETH","https://etherscan.io","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup plus read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or token discovery."),
    ("solana","Solana","L1","ACCOUNT_BASED","SOL","https://explorer.solana.com","PARTIALLY_SUPPORTED",("solana_finalized_slot","solana_token_supply","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Read-only public RPC finalized slot and exact mint supply plus address-driven DEX pair lookup; no transaction history indexer or holder analytics."),
    ("eip155:56","BNB Smart Chain","L1","EVM","BNB","https://bscscan.com","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or historical metrics."),
    ("tron","TRON","L1","ACCOUNT_BASED","TRX","https://tronscan.org","PARTIALLY_SUPPORTED",("tron_latest_block_height","tron_account_balance_sun","trc20_decimals","trc20_total_supply_raw","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Read-only TRON full-node latest block and native TRX account balance plus DEX Screener pair lookup; TRC-20 name/symbol/decimals/raw totalSupply are read for exact supplied contract and caller addresses; TRC-20 balances, transfer history, holder analytics and token discovery are not covered."),
    ("hyperliquid","Hyperliquid","L1","APP_SPECIFIC","HYPE","https://app.hyperliquid.xyz","PARTIALLY_SUPPORTED",("perp_mark_price","perp_oracle_price","perp_funding_rate","perp_open_interest","perp_notional_volume_24h","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Native public perpetual context adapter plus optional DEX spot pair lookup; no order-book depth snapshots, liquidations, historical candles or on-chain indexer."),
    ("eip155:43114","Avalanche C-Chain","L1","EVM","AVAX","https://snowtrace.io","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or historical metrics."),
    ("sui","Sui","L1","OBJECT_BASED","SUI","https://suiscan.xyz","PARTIALLY_SUPPORTED",("sui_latest_checkpoint","sui_coin_total_supply","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Read-only public RPC coin metadata and total supply for exact Move coin type plus DEX pair lookup; no transaction history or holder analytics."),
    ("aptos","Aptos","L1","ACCOUNT_BASED","APT","https://explorer.aptoslabs.com","PARTIALLY_SUPPORTED",("aptos_coin_decimals","aptos_fa_decimals","aptos_ledger_version","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Read-only Aptos REST metadata for legacy CoinInfo types and ledger version plus address-driven DEX pair lookup; modern Fungible Asset Metadata decimals are supported by exact metadata-object address; supply, balances, holders and transaction history are not covered."),
    ("cardano","Cardano","L1","EUTXO","ADA","https://cardanoscan.io","RESEARCH_ONLY",(),"No Cardano indexer adapter."),
    ("ton","TON","L1","ACCOUNT_BASED","TON","https://tonviewer.com","PARTIALLY_SUPPORTED",("ton_masterchain_seqno","ton_account_balance_nanotons","jetton_total_supply_raw","jetton_mintable_flag","dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Read-only TON Center masterchain sequence and raw account balance for exact raw-format address; exact Jetton master raw total supply and mintable flag are supported, but decimals, transaction history, holder analytics and token discovery are not covered; DEX Screener pair lookup is separate."),
    ("near","NEAR Protocol","L1","ACCOUNT_BASED","NEAR","https://nearblocks.io","RESEARCH_ONLY",(),"No NEAR-specific adapter."),
    ("xrpl","XRP Ledger","L1","LEDGER","XRP","https://livenet.xrpl.org","RESEARCH_ONLY",(),"No XRPL-specific adapter."),
    ("stellar","Stellar","L1","LEDGER","XLM","https://stellar.expert","RESEARCH_ONLY",(),"No Horizon/Soroban adapter."),
    ("internet-computer","Internet Computer","L1","CANISTER","ICP","https://dashboard.internetcomputer.org","RESEARCH_ONLY",(),"No ICP-specific adapter."),
    # L2 / scaling
    ("eip155:8453","Base","L2","EVM","ETH","https://basescan.org","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or historical metrics."),
    ("eip155:42161","Arbitrum One","L2","EVM","ETH","https://arbiscan.io","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or historical metrics."),
    ("eip155:10","OP Mainnet","L2","EVM","ETH","https://optimistic.etherscan.io","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; read-only chain-ID-verified public JSON-RPC for contract code, block height and ERC-20 total supply; no full transaction indexer or historical metrics."),
    ("eip155:137","Polygon PoS","L2","EVM","POL","https://polygonscan.com","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd","evm_contract_bytecode_bytes","evm_latest_block_number","erc20_total_supply"),"Exact contract-address DEX pair lookup only; Polygon ecosystem networks not all integrated."),
    ("starknet","Starknet","L2","CAIRO","STRK","https://starkscan.co","RESEARCH_ONLY",(),"No Starknet-specific adapter."),
    ("eip155:59144","Linea","L2","EVM","ETH","https://lineascan.build","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Exact contract-address DEX pair lookup only; no Linea RPC/indexer."),
    ("eip155:534352","Scroll","L2","EVM","ETH","https://scrollscan.com","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Exact contract-address DEX pair lookup only; no Scroll RPC/indexer."),
    ("eip155:5000","Mantle","L2","EVM","MNT","https://mantlescan.xyz","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Exact contract-address DEX pair lookup only; no Mantle RPC/indexer."),
    ("eip155:42220","Celo","L2","EVM","CELO","https://celoscan.io","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Exact contract-address DEX pair lookup only; no Celo RPC/indexer."),
    ("skale","SKALE","L2","EVM_SIDECHAIN","SKL","https://elated-tan-saki.explorer.mainnet.skalenodes.com","RESEARCH_ONLY",(),"Network-specific explorer; no verified general adapter."),
    ("stacks","Stacks","L2","UTXO_SMART_CONTRACT","STX","https://explorer.hiro.so","RESEARCH_ONLY",(),"No Stacks-specific adapter."),
    # Interoperability
    ("polkadot","Polkadot","INTEROP","PARACHAIN","DOT","https://polkadot.subscan.io","RESEARCH_ONLY",(),"No Substrate indexer adapter."),
    ("cosmos","Cosmos Hub","INTEROP","TENDERMINT","ATOM","https://www.mintscan.io/cosmos","RESEARCH_ONLY",(),"Cosmos is an ecosystem; each chain needs a distinct chain ID and adapter."),
    ("noble","Noble","INTEROP","COSMOS_APPCHAIN","USDN","https://www.mintscan.io/noble","RESEARCH_ONLY",(),"No Noble-specific adapter; do not conflate Noble assets with ecosystem-wide transfers."),
    # Privacy, forks and legacy
    ("monero","Monero","PRIVACY_LEGACY","UTXO_PRIVACY","XMR","https://xmrchain.net","RESEARCH_ONLY",(),"Privacy design limits public attribution; no transaction analytics adapter."),
    ("zcash","Zcash","PRIVACY_LEGACY","UTXO_PRIVACY","ZEC","https://zcashblockexplorer.com","RESEARCH_ONLY",(),"Shielded activity is not generally attributable from public data."),
    ("eip155:61","Ethereum Classic","PRIVACY_LEGACY","EVM","ETC","https://etc.blockscout.com","PARTIALLY_SUPPORTED",("dex_pool_liquidity_usd","dex_volume_24h_usd","dex_buys_24h","dex_sells_24h","dex_price_usd"),"Exact address DEX pair lookup only; no ETC RPC/indexer."),
    ("bitcoincash","Bitcoin Cash","PRIVACY_LEGACY","UTXO","BCH","https://blockchair.com/bitcoin-cash","RESEARCH_ONLY",(),"No BCH UTXO adapter."),
    ("dogecoin","Dogecoin","PRIVACY_LEGACY","UTXO","DOGE","https://dogechain.info","RESEARCH_ONLY",(),"No Dogecoin UTXO adapter."),
    ("tezos","Tezos","PRIVACY_LEGACY","ACCOUNT_BASED","XTZ","https://tzkt.io","RESEARCH_ONLY",(),"No TzKT adapter."),
    ("nano","Nano","PRIVACY_LEGACY","BLOCK_LATTICE","XNO","https://nanolooker.com","RESEARCH_ONLY",(),"No Nano-specific adapter."),
    ("hedera","Hedera","PRIVACY_LEGACY","HASHGRAPH","HBAR","https://hashscan.io/mainnet","RESEARCH_ONLY",(),"No Hedera Mirror Node adapter."),
)


def _build_registry() -> tuple[Chain, ...]:
    rows = []
    for network_id, name, group, architecture, native, explorer, status, metrics, limits in _ROWS:
        rows.append(Chain(
            network_id=network_id, canonical_name=name, group=group,
            architecture=architecture, native_asset=native,
            explorer_url=explorer, integration_status=status,
            supported_metrics=tuple(metrics), limitations=limits,
        ))
    ids = [row.network_id for row in rows]
    names = [row.canonical_name for row in rows]
    if len(ids) != len(set(ids)) or len(names) != len(set(names)):
        raise RuntimeError("Chain registry contains duplicate identifiers or names")
    if any(row.integration_status not in SUPPORTED_STATUSES for row in rows):
        raise RuntimeError("Chain registry contains an invalid integration status")
    return tuple(rows)


CHAIN_REGISTRY = _build_registry()
CHAIN_BY_ID = {chain.network_id: chain for chain in CHAIN_REGISTRY}


def list_chains(*, group: str | None = None, status: str | None = None) -> list[dict]:
    """Return stable, JSON-ready chain metadata, optionally filtered."""
    if status is not None and status not in SUPPORTED_STATUSES:
        raise ValueError(f"Unknown integration status: {status}")
    return [
        asdict(chain) for chain in CHAIN_REGISTRY
        if (group is None or chain.group == group)
        and (status is None or chain.integration_status == status)
    ]


_NETWORK_ALIASES = {
    "ethereum": "eip155:1", "eth-mainnet": "eip155:1", "ethereum-mainnet": "eip155:1",
    "bsc": "eip155:56", "bnb-smart-chain": "eip155:56", "binance-smart-chain": "eip155:56",
    "polygon": "eip155:137", "polygon-pos": "eip155:137",
    "optimism": "eip155:10", "op-mainnet": "eip155:10",
    "arbitrum": "eip155:42161", "arbitrum-one": "eip155:42161",
    "base": "eip155:8453",
    "avalanche": "eip155:43114", "avalanche-c-chain": "eip155:43114",
    "solana": "solana", "tron": "tron", "sui": "sui", "aptos": "aptos",
    "hyperliquid": "hyperliquid", "bitcoin": "bitcoin",
}


def resolve_network_id(value: str | None) -> str | None:
    """Resolve a provider chain slug or canonical ID to the registry network ID."""
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().casefold().replace("_", "-")
    if normalized in CHAIN_BY_ID:
        return CHAIN_BY_ID[normalized].network_id
    if normalized in _NETWORK_ALIASES:
        resolved = _NETWORK_ALIASES[normalized]
        return resolved if resolved in CHAIN_BY_ID else None
    for chain in CHAIN_REGISTRY:
        if normalized == chain.canonical_name.casefold():
            return chain.network_id
    return None


def get_chain(network_id: str) -> Chain | None:
    """Resolve by canonical network ID; ticker symbols are never identifiers."""
    resolved = resolve_network_id(network_id)
    return CHAIN_BY_ID.get(resolved) if resolved else None


def registry_summary() -> dict:
    counts = {status: 0 for status in sorted(SUPPORTED_STATUSES)}
    for chain in CHAIN_REGISTRY:
        counts[chain.integration_status] += 1
    return {"total": len(CHAIN_REGISTRY), "by_status": counts}


def seed_chain_registry(connection, *, updated_at: str) -> int:
    """Idempotently upsert registry metadata into an initialized SQLite database."""
    import json
    if not isinstance(updated_at, str) or not updated_at.strip():
        raise ValueError("updated_at is required")
    for chain in CHAIN_REGISTRY:
        connection.execute(
            """INSERT INTO chains (
                network_id, canonical_name, network_group, architecture, native_asset,
                explorer_url, integration_status, supported_metrics_json, limitations, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(network_id) DO UPDATE SET
                canonical_name=excluded.canonical_name,
                network_group=excluded.network_group,
                architecture=excluded.architecture,
                native_asset=excluded.native_asset,
                explorer_url=excluded.explorer_url,
                integration_status=excluded.integration_status,
                supported_metrics_json=excluded.supported_metrics_json,
                limitations=excluded.limitations,
                updated_at=excluded.updated_at""",
            (chain.network_id, chain.canonical_name, chain.group, chain.architecture,
             chain.native_asset, chain.explorer_url, chain.integration_status,
             json.dumps(chain.supported_metrics), chain.limitations, updated_at),
        )
    return len(CHAIN_REGISTRY)
