# Multi-chain research CLI

The initial 13-network scope is exposed through the read-only `multichain` command group.

## Discover candidate token profiles

```bash
python -m bd_master multichain discover --network-ids eip155:1 solana eip155:56 eip155:8453
```

Add `--profiles-only` to omit the latest/top boost feeds. Discovery returns public profile/promotion candidates only. It does not establish project ownership, buyer intent, ability to pay, or qualification. Each candidate remains `REVIEW_REQUIRED`.

The accepted network identifiers are:

- Ethereum: `eip155:1`
- Solana: `solana`
- BNB Smart Chain: `eip155:56`
- Base: `eip155:8453`
- Arbitrum One: `eip155:42161`
- Polygon PoS: `eip155:137`
- TRON: `tron`
- Avalanche C-Chain: `eip155:43114`
- TON: `ton`
- Sui: `sui`
- Aptos: `aptos`
- OP Mainnet: `eip155:10`
- Hyperliquid: `hyperliquid`

## Preview an exact token's DEX market observations

```bash
python -m bd_master multichain snapshot \
  --network-id eip155:1 \
  --asset-id 0x0000000000000000000000000000000000000000 \
  --dry-run
```

Dry-run fetches the public pair observations but does not initialize or write the SQLite database.

## Persist a snapshot

```bash
python -m bd_master multichain snapshot \
  --network-id eip155:1 \
  --asset-id 0x0000000000000000000000000000000000000000 \
  --db bd_master.sqlite3
```

Omit `--dry-run` to persist the returned observations. Replace the example asset with the exact verified token contract/mint identifier. A ticker or project name is not an asset identifier.

## Safety and interpretation

- Commands perform read-only public-source requests; no signing, trading, transfers, outreach or payment execution occurs.
- A candidate profile or boost is promotional/profile visibility only, not a commercial buying signal.
- DEX observations are pair-level provider reports, initially `UNVERIFIED`; missing values remain unavailable.
- Exact token identity is matched against the base or quote token returned for the requested network.
- The CLI does not attribute a token to a company and does not qualify a prospect.
- Persisted observations are market research evidence only. A human-reviewed, independently sourced commercial case is still required.
- Public-source terms and commercial-use permissions remain subject to the provider review documented in the integration matrix.


## Live source smoke test

The GitHub Actions `live-smoke` workflow is manually dispatched only. It now includes one read-only DEX Screener latest-profile request covering the 13 priority chain slugs and writes per-chain candidate counts plus source retrieval time to the workflow summary. It does not persist candidate data or treat a zero count as absence of chain activity. Run it from the repository's **Actions → live-smoke → Run workflow** interface when you want a fresh live-source check. The normal CI suite tests adapters with deterministic fixtures; it is not a substitute for this live-source run.
