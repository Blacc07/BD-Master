# Public token and pool discovery

BD Master now includes a free, read-only discovery adapter for two public
market-data sources:

- **DEX Screener:** latest token profiles, latest/top boosted tokens, and
  pair search. Official reference: https://docs.dexscreener.com/api/reference
- **GeckoTerminal API V2:** cross-network newly indexed pools. Official docs:
  https://api.geckoterminal.com/docs/index.html

## Run

```bash
python -m bd_master token-discovery
python -m bd_master token-discovery --query "market maker" --query "new token listing"
python -m bd_master token-discovery --gecko-pages 2 --output exports/token-discovery.json
```

The command prints JSON by default. An output file is optional and is not
overwritten unless `--overwrite` is explicitly supplied. It does not persist
records into the company database.

The discovery command is now available from BD Master's main CLI. It exports a separate research batch and does not write to the company database or qualify leads.\n\n## Usage

```python
from bd_master.sources.token_discovery import PublicTokenDiscovery

batch = PublicTokenDiscovery().discover(
    search_queries=("market maker", "new token listing"),
    gecko_pages=2,
)
for candidate in batch.candidates:
    print(candidate["chain_id"], candidate["token_address"], candidate["signals"])
print(batch.source_status)
```

No API keys or paid services are required by these public endpoints. The
adapter is read-only, uses bounded requests/responses and retries, validates
the API host and redirects, and isolates source failures. GeckoTerminal's
public API documents an approximate 10 requests/minute limit and one-minute
caching; keep page counts conservative. DEX Screener documents 60 requests/minute
for profile/boost endpoints and 300 requests/minute for pair search.

## Meaning and safeguards

The output is a **research candidate**, never a qualified company or lead.
Boosts may reflect paid promotion. A pool/token can be unrelated to the legal
entity named in its metadata. DEX pair volume/liquidity and pool reserves are
venue observations, not proof of company-controlled trading, HFT, market-making,
payment activity, buyer intent, or ability to pay.

Every candidate is marked `qualification_usable=false`. It must pass BD
Master's existing company identity, evidence, review, service-matching,
commercial-metric, and submission gates. Do not use token symbols alone for
company attribution. Missing values remain null; no metric is inferred.

The adapter preserves source URLs, chain/address identity, signal types, and
market-context fields. It deduplicates by lowercase chain plus token address,
while retaining signals and source provenance from each source. Partial source
outages are reported in `source_status` without discarding successful results.

This increment does not automatically write token candidates into the company
database, create companies, qualify prospects, or trigger outreach. It is a
safe discovery integration layer to be wired into the existing analyst-review
pipeline after acceptance tests.
