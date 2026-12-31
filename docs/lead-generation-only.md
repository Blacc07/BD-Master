# Lead-generation-only operating scope

## Product boundary

BD Master discovers, researches, qualifies, ranks and exports prospective customers for the owner's approved services:

- HFT & Market Making
- CEX/DEX Liquidity Management
- Crypto Payment Infrastructure

BD Master is not an outreach platform. It must not send email, direct messages, social messages, connection requests, proposals or follow-ups. It must not create campaigns, sequences, mailboxes or automated sender integrations. The owner handles all prospect contact manually outside BD Master.

## What a lead record must contain

A qualified lead should retain, where available:

- Verified company identity and official website.
- The matching service/opportunity type.
- Evidence-backed reason the company may need that service.
- Source URLs, excerpts, observation dates and provenance.
- Independent-source corroboration and evidence freshness.
- Explainable qualification and service-fit scores (never presented as probabilities).
- Publicly disclosed decision-maker candidates and their source pages.
- Explicit unknowns, contradictory evidence and unavailable sources.

Market expansion, trading activity, liquidity conditions, relevant hiring and payment-platform activity are service-fit signals. They must be supported by source evidence and reviewed against the actual service. Do not require a company to announce a need, seek an external provider, publish an RFP or disclose procurement intent.

## Zero-cost research boundary

Use only the configured public RSS/Atom feeds, official company websites and public source material. Configured Google News RSS queries are free discovery inputs, not a guaranteed or contracted search API. They should surface market, project, token, liquidity and payment-platform activity rather than procurement or vendor-selection announcements. Google News RSS is an experimental, undocumented endpoint; a feed outage must be reported as unavailable, not converted into zero activity or silently treated as a successful empty search.

Do not add paid enrichment vendors, paid search APIs, premium datasets, paid hosting, credit-card trials or paid database services. Respect source terms, robots policies, rate limits, data minimisation and applicable privacy rules. Never scrape behind logins or guess personal contact details.

## Unified manual lead-generation run

For an already provisioned local environment and database, use the unified runner:

```bash
python -m bd_master lead-run \
  --db bd_master.sqlite3 \
  --pipeline market_making_hft \
  --research-contacts \
  --token-discovery-max-dex-market-candidates 20 \
  --multichain-max-candidates 10 \
  --export-multichain-dossiers-jsonl exports/token-research-dossiers.jsonl \
  --export-token-research-json exports/token-company-research.json \
  --export-token-company-prospects-csv exports/token-company-prospects.csv \
  --export-company-domain-prospects-json exports/company-domain-prospects.json \
  --export-company-domain-prospects-csv exports/company-domain-prospects.csv \
  --export-prospects-jsonl exports/service-prospect-candidates.jsonl \
  --export-qualified-jsonl exports/qualified-submissions.jsonl \
  --fail-on-error
```

The default run now combines:
- configured RSS/Atom discovery and the existing evidence-first company research cycle;
- bounded multi-source token discovery (DEX Screener public endpoints by default; Pump.fun's undocumented frontend route is disabled; CoinGecko Demo is excluded because its free licence does not grant commercial use; CoinMarketCap Basic and DEXTools Free are optional and require their respective free API keys);
- exact-chain/address DEX pool observations for up to 20 token candidates across the 13 priority networks; the highest-liquidity individual pool is used without cross-pool sums, and pool volume/liquidity remains separate from project-wide turnover;
- bounded read-only Binance and Coinbase spot order-book context for up to 20 distinct symbols by default in `lead-run`; ticker-only matches remain `SYMBOL_ONLY_UNVERIFIED` and cannot qualify a CEX prospect;
- optional full first-party multichain dossier research and source-attributed reports across the 13 priority networks;
- free DuckDuckGo company-domain discovery across both HFT/liquidity and crypto-payment pipelines by default, followed by bounded first-party identity, service-fit and public contact research;
- first-party exact-address token-to-company attribution, public company contact routes and official crypto-payment page research;
- existing service-fit prospect candidates and previously qualified submissions.

Web-discovered domains are research candidates only: search-result hosts are not assumed to be the named company, first-party identity evidence is required, and neither domain fit nor service context should be turned into a buyer-intent claim. The token-company report, optional multichain dossiers and service-prospect queue are separate outputs. Exact-address pool metrics can create a token-level market-gap research candidate when a triage threshold is met (for example, 24h pool volume at least 5x pool liquidity); this does not prove weak executable liquidity, project-wide turnover or service need. Human review must validate exact asset/pair mapping, venue importance, persistence, slippage, depth and pool scope before promotion. Token profiles, boosts, pool observations and token-derived market weaknesses do not become company leads unless the exact chain/contract-to-company relationship is verified. Research dossiers remain unqualified review artifacts; only the existing evidence-backed company qualification path can create a qualified submission. The run never sends outreach.

GeckoTerminal is excluded from the unified default because its API-specific commercial-use terms remain to be confirmed. Opt in explicitly with `--token-discovery-gecko-pages 1` and/or `--multichain-include-geckoterminal` only after the operator has accepted the applicable API terms. CoinMarketCap and DEXTools API calls require explicit opt-in flags and their respective configured keys; no paid plan is permitted. Token-to-company attribution is capped at 20 hypotheses by default; raise the cap only after reviewing the resulting request volume.

Use `--skip-company-domain-discovery` to omit free web-domain discovery and first-party service/contact research. Use `--skip-token-discovery` to skip token discovery, exact-address DEX market observations, attribution and payment/contact research. `--skip-multichain` skips only the supplemental full-dossier research; exact-address pool metrics remain part of token discovery. `--skip-token-discovery-cex-orderbooks` omits the bounded CEX context snapshots. A failed or unavailable source remains visible as a partial run; do not relax qualification thresholds to increase lead counts.

For the autonomous reviewed-evidence qualification cycle, the separate command remains available:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --autonomous --fail-on-error
python -m bd_master submissions --db bd_master.sqlite3 --export-csv exports/qualified-leads.csv
```

The autonomous run requires the configured analyst credential and only emits leads that pass signed evidence-promotion, freshness, identity, hard-gate, metric and qualification rules.

## Output and safety

CSV/JSON outputs are lead research deliverables only. They are not outreach authorisation. BD Master must not contact prospects or perform external commercial actions. Do not publish plaintext prospect data in public GitHub logs, commits or artifacts; follow the encrypted-state and report-handling procedures in the zero-budget operating model.

## Release status

This scope reduces the product to lead discovery and qualification, but does not waive production acceptance. The manual batch mode, protected state configuration, encrypted backup/restore, live-source smoke test and real-prospect shadow trial must be evidenced before claiming production readiness. Scheduled runs, hosted dashboards, reviewer API, outreach, trading and payment execution remain out of scope.