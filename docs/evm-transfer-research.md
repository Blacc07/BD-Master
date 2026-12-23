# EVM ERC-20 transfer research

This adapter adds bounded, read-only ERC-20 `Transfer` event observation for one explicitly supplied EVM token contract and block range.

## Free RPC option

PublicNode documents a free, shared Ethereum HTTPS JSON-RPC endpoint at `https://ethereum-rpc.publicnode.com`. It supports `eth_getLogs` without an account, but is rate-limited and best-effort; archive requests require a token. Configure another compatible HTTPS endpoint if needed. No API key is embedded or required by the adapter itself.

The adapter uses standard `eth_chainId`, `eth_getLogs`, `eth_getBlockByNumber`, and `eth_call` JSON-RPC methods. It verifies the returned chain ID, requires the exact token contract address, and limits each inclusive query to 2,000 blocks and 5,000 logs. By default, it fetches block headers for distinct transfer blocks (up to 200 per call), verifies each returned block hash against the log's block hash, and attaches UTC timestamps. Split the range if more than 200 distinct blocks contain transfers. Timestamp enrichment can be explicitly disabled with `include_block_timestamps=False`.

## Usage

```python
from bd_master.sources.evm_transfer_research import EvmErc20TransferResearch

adapter = EvmErc20TransferResearch(
    "https://ethereum-rpc.publicnode.com",
    chain_id=1,
)
result = adapter.fetch_transfers(
    "0x0000000000000000000000000000000000000000",  # replace with an exact token contract
    from_block=21_000_000,
    to_block=21_000_100,
    token_decimals=6,  # supplied by caller; not verified by this adapter
    token_label="caller-supplied label",  # display hint only; not verified
)
metadata = adapter.fetch_token_metadata(
    "0x0000000000000000000000000000000000000000"
)
# Contract-reported values; not evidence of stablecoin status or legitimacy.
```

## Contract-reported token metadata

Call `adapter.fetch_token_metadata(exact_token_contract)` to read `name()`, `symbol()`, and `decimals()` from the exact contract using `eth_call`. The result records chain, contract, RPC URL, retrieval time, individual field errors, and whether all three values were returned. ERC-20 name and symbol are optional in practice; a contract may revert or return non-standard encodings, in which case that field remains unavailable. The adapter supports standard ABI dynamic strings and bytes32 string encodings. Decimals are accepted only in the range 0–36.

These are **contract-reported** values, not certified metadata. They do not prove token legitimacy, issuer identity, stablecoin status, reserves, redemption rights, or fiat backing. Do not use the symbol or name alone to identify an asset. Metadata remains `qualification_usable: false`.

## UTC activity summaries

Transfer rows now include `block_timestamp_utc` and `block_timestamp_unix` when timestamp enrichment is enabled. The adapter checks the block header hash against the log's block hash to detect inconsistent responses or a possible chain reorganisation. The company-wallet integration can group matched transfers into UTC calendar-day buckets, but only when every retained row has a timestamp. These are counts and raw token amounts for the exact disclosed address and contract, not payment activity or customer usage.

## Interpretation boundary

The output is deliberately marked `qualification_usable: false`. An ERC-20 transfer log proves only that a token contract emitted a transfer event on the specified chain. It does **not** prove:

- that the token is a stablecoin or has a reliable fiat value;
- that either address belongs to the named company;
- that the transfer was a customer payment rather than treasury movement, exchange activity, payroll, incentives, bridge activity, or another transfer;
- that the company operates a crypto-payment product or has merchant adoption;
- that transfer count or amount represents revenue or payment volume.

Do not populate the Crypto Payments `payment_activity` metric from these observations. Future company attribution must cite an official first-party source explicitly associating the company with the wallet, and payment-use evidence must independently establish the commercial context. A lack of events in a bounded window is not proof of no payment adoption.

## Reliability and safety

- HTTPS only; no embedded URL credentials.
- Short request timeout and 2 MB response cap.
- Exact chain ID, token contract, and bounded block interval.
- Strict log shape validation; malformed responses fail closed.
- No transaction submission, wallet connection, signing, or private-key handling.
- Public RPC endpoints can be rate-limited, unavailable, reorg-affected, or non-archive.
- Caller-supplied token decimals/label are metadata only, not verified token facts.
