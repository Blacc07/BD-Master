# Wallet transfer activity evidence integration

The `build_wallet_transfer_activity` function joins a validated
`FIRST_PARTY_DISCLOSURE_CANDIDATE` wallet record to the exact chain and token
contract in a bounded `ERC20_TOKEN_TRANSFER` observation.

It requires matching chain IDs, the disclosed wallet address, the observed
token contract, valid HTTPS provenance, timezone-aware observation times, and
transfer rows within the queried block interval. Duplicate logs are removed
using chain ID, transaction hash, log index, and token contract. Counts are
reported relative to the disclosed address (inbound/outbound), with distinct
counterparty addresses and a raw integer amount sum for a single token contract
and decimal convention.

## Important boundaries

- Output is `ATTRIBUTED_WALLET_TRANSFER_ACTIVITY_CANDIDATE`, never payment activity.
- A wallet mention on an official site is not cryptographic proof of ownership.
- Transfer direction does not identify receipts, payouts, customers, or business purpose.
- Raw transfers do not prove stablecoin status, payment intent, adoption, revenue, or volume.
- An empty bounded query means no matching logs were returned in that range, not that no payments occurred.
- The current adapter does not fetch block timestamps, so daily activity buckets are deliberately not inferred.
- A separate first-party crypto-payment disclosure is not automatically linked to a wallet or transfer.
- The result is always `qualification_usable: false`; do not map it to `payment_activity`.

Example:

```python
from bd_master.sources.company_wallet_evidence import record_wallet_disclosure
from bd_master.sources.evm_transfer_research import EvmErc20TransferResearch
from bd_master.sources.payment_activity_research import build_wallet_transfer_activity

wallet = record_wallet_disclosure(
    company_name="Example Payments",
    official_site_url="https://example.com",
    source_page_url="https://example.com/docs/wallet",
    source_page_title="Wallet details",
    excerpt="Our published wallet is 0x...",
    observed_at="2026-12-23T09:00:00+00:00",
    chain_id="1",
    wallet_address="0x...",
)
rpc = EvmErc20TransferResearch(
    "https://ethereum-rpc.publicnode.com", chain_id=1
)
observations = rpc.fetch_transfers(
    "0x...", from_block=20_000_000, to_block=20_000_100, token_decimals=6
)
candidate = build_wallet_transfer_activity(wallet, observations)
```

The example addresses and block range are placeholders. Supply only addresses
and official URLs independently verified from source material.


## Daily activity and token metadata

When the transfer adapter's default timestamp enrichment is enabled, each log is joined to its block header and the returned block hash must match the log's block hash. The integration groups retained transfers by UTC calendar day, separately counting inbound/outbound direction relative to the disclosed address and raw amount sums. It does not interpret those counts as payments.

An optional `token_metadata` argument accepts output from `EvmErc20TransferResearch.fetch_token_metadata` only when chain ID and exact contract address match. If on-chain decimals are available, they must match the transfer rows. Name, symbol, and decimals are contract-reported metadata and do not prove legitimacy, stablecoin status, reserves, issuer identity, or fiat backing.
