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
- Token profile/pool discovery is a candidate-generation stage and does not itself qualify a prospect.
- The multichain research command applies configured market-gap thresholds automatically; no analyst approval is required for that prospecting decision.
- A detected market weakness is not proof of buyer intent, ability to pay, issuer ownership or a mandate. Company-level attribution still requires first-party evidence for the exact chain and contract.
- Formal qualified submissions remain separate and must satisfy their pipeline-specific evidence/identity gates; that formal submission state is not a human-review gate for automatic market-gap prospect qualification.
- Public-source terms and commercial-use permissions remain subject to the provider review documented in the integration matrix.


## Live source smoke test

The GitHub Actions live-smoke workflow is manually dispatched only. It includes a read-only DEX Screener latest-profile request covering the 13 priority chain slugs and a bounded GeckoTerminal new/trending-pool request covering up to three networks. It writes per-source candidate counts and request metadata to the workflow summary. It does not persist candidate data or treat a zero count as absence of chain activity. Run it from the repository's **Actions → live-smoke → Run workflow** interface when you want a fresh live-source check. The normal CI suite tests adapters with deterministic fixtures; it is not a substitute for this live-source run.


## Join discovery to market-gap research and export dossiers

The bounded research command joins newly discovered DEX Screener profiles to exact-address DEX market observations and can optionally add GeckoTerminal pool candidates:

```bash
python -m bd_master multichain research \
  --network-ids eip155:1 solana eip155:8453 \
  --include-geckoterminal --gecko-max-networks 3 \
  --max-candidates 20 \
  --export-dossiers-jsonl out/multichain-prospects.jsonl
```

The dossier export preserves chain/contract identity, market observations, weakness signals, score breakdowns, source URLs and unknown fields. A market-gap signal automatically creates an AUTO_QUALIFIED_PROSPECT at the token/market prospecting layer. Company names are attached only after verified first-party token-to-company attribution; tickers and symbols alone are never enough.

## Discover GeckoTerminal pools separately

```bash
python -m bd_master multichain pool-discover \
  --network-ids eip155:1 solana eip155:8453 \
  --include-trending --max-networks 3
```

GeckoTerminal requests are bounded to at most three networks and six new/trending endpoint calls per invocation. Its pool visibility records remain discovery-only and do not imply buyer intent or qualification.

