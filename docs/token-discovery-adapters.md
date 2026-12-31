# Public token and pool discovery

BD Master includes free, read-only adapters for public market-discovery data:

- **DEX Screener:** latest token profiles, latest/top boosted tokens and pair search.
  Reference: https://docs.dexscreener.com/api/reference
- **GeckoTerminal API V2:** newly indexed pools across supported networks.
  Reference: https://api.geckoterminal.com/docs/index.html

## Run

Print a research batch without database writes:

```bash
python -m bd_master token-discovery
python -m bd_master token-discovery --query "market maker" --query "new token listing"
python -m bd_master token-discovery --gecko-pages 2 --output exports/token-discovery.json
```

Persist discoveries in the separate review-only SQLite queue:

```bash
python -m bd_master token-discovery --persist --db bd_master.sqlite3
python -m bd_master token-candidates --db bd_master.sqlite3 --limit 100
python -m bd_master token-candidates set-state 12 IN_REVIEW --actor analyst --notes "Verify official project identity"
python -m bd_master token-candidates set-state 12 DISMISSED --actor analyst --notes "No attributable operating company found"
python -m bd_master token-candidates link-company 12 COMPANY_UUID --actor your-github-login --notes "Official project domain independently checked"
python -m bd_master token-candidates research 12 --persist
python -m bd_master token-candidates observations --limit 100
```

The persistent queue is deduplicated by chain and token address. Repeat runs
update last-observed time, merge signal types and source provenance, and retain
market observations. The queue does not create company rows or discovery
signals, does not create evidence, and does not qualify or submit prospects.
Candidate status starts as `UNREVIEWED`; operators may move it to `IN_REVIEW` or `DISMISSED`. Every actual state change is appended to a review-event history with actor, timestamp and optional notes. Review status never changes `qualification_usable=0`.

A token can be linked to an **already registered** company only while `IN_REVIEW`, after the project URL and company website pass an exact HTTPS hostname match. The link command requires an authenticated GitHub CLI session (`gh auth login`); a supplied actor label must match the authenticated account. Links are immutable and audited. The workflow never creates a company or opportunity and never adds qualification evidence. A domain match is attribution evidence for further human research, not proof that the company controls the token or operates the token project.

First-party project research is available only for `IN_REVIEW` token candidates with an HTTPS project URL. It uses the bounded SSRF-resistant first-party fetcher (public-IP pinning, same-site redirects, size/time limits), extracts same-domain Schema.org organization assertions, and records literal phrase matches for HFT/market-making, CEX/DEX liquidity and crypto-payment topics. These are **unreviewed observations**, not independently verified identity, service need, qualification evidence or a score. Research can be refreshed and is stored separately from companies and qualification evidence. `set-state` and `link-company` both require an authenticated GitHub CLI reviewer; actor text alone is not accepted.

## Meaning and safeguards

A token, pool, boost or DEX pair is a **research lead**, not proof of a legal
company, company ownership, HFT/market-making activity, payment infrastructure,
service need or ability to pay. Boosts may reflect paid promotion. Venue
liquidity, volume and pool reserves are observations only. Token symbols must
not be used alone to attribute activity to a company.

Every candidate remains non-qualifying. It must pass BD Master's existing
company identity, evidence, analyst review, service-matching, commercial-metric
and submission gates before it can become a qualified prospect. Missing values
remain null; no metric is inferred. Source URLs and provenance are retained.

The adapters use bounded HTTPS requests, response limits, retries and
same-host redirect validation. Independent source failures are reported
without discarding successful results. No API keys or paid services are
required for these selected public endpoints; public rate limits still apply,
so page counts should remain conservative.

The system does not send outreach. All discovery and persistence are research
operations only.


## Free web prospect discovery

BD Master now includes the free DuckDuckGo HTML search pattern adapted from
Duo-machina/ProspectFinder (Apache-2.0; licence retained in
`licenses/ProspectFinder-APACHE-2.0.txt`). The adapter uses the HTML endpoint
first and DuckDuckGo Lite as a fallback. It does not fall back to Tavily,
Serper, Google, or any paid provider.

Run a dry run first:

```bash
python -m bd_master web-search-discovery --dry-run
```

Persist the search results as ordinary, unqualified discovery signals:

```bash
python -m bd_master web-search-discovery --db bd_master.sqlite3
```

Limit the search to one service pipeline:

```bash
python -m bd_master web-search-discovery --pipeline market_making_hft
python -m bd_master web-search-discovery --pipeline crypto_payments
```

The default run performs up to twelve targeted searches (six per pipeline),
returns at most ten results per query, waits between queries, deduplicates
results by pipeline and destination URL, and records source URLs and matched
search terms. DuckDuckGo can throttle or change its HTML; individual failures
are isolated and reported. This is a free public-web discovery route, not an
availability guarantee.

Search results are leads for analyst review, not verified companies or proof
of service need. The search command creates no company records, adds no
qualification evidence, sends no outreach, and uses no paid search API.
Use the existing signal review and first-party company research workflow before
promoting any result.


## Additional crypto discovery routes (free tiers only)

The multi-source token discovery command now also supports:
- **CoinMarketCap Basic API (free)** — DEX token search at
  `/v1/dex/search`. Configure `CMC_API_KEY` from the free Basic plan. This
  keeps the integration on the provider's authenticated commercial-use tier;
  the keyless public route is not used by BD Master for commercial prospecting.
  The Basic plan is currently free, includes 15,000 monthly call credits, and
  carries commercial-use rights.
- **DEXTools API Free tier** — `/v3/features/{chain}/hotpairs`. This provides
  hot-pair activity, not a new-listing feed. It is enabled only when
  `DEXTOOLS_API_KEY` is configured. The Free plan currently advertises
  10,000 monthly credits and 60 requests/minute, with no payment method required.

Pump.fun's official Developer API is not used: its documented Developer API requires a paid subscription and focuses on read-only social data, while the older frontend token feed is undocumented and is disabled. No unofficial frontend endpoint is treated as a production source.

No paid fallback is configured. Missing optional keys are reported as
`SKIPPED_NO_KEY`, not as source failures. Keep API keys in environment
variables; never commit them to the repository. The DEXTools free-tier quota is a provider limit and may change. CoinGecko's
Demo API is deliberately not integrated: its free Demo licence does not include
commercial rights, while its commercial Basic tier is paid and conflicts with
the $0 policy. CoinGecko can still be used as a manually reviewed public
listing reference, but BD Master does not ingest Demo API data. Pump.fun's
frontend API is an unofficial public endpoint and may change without notice.

Example:

```bash
export CMC_API_KEY="..."        # free Basic key; commercial-use tier
export DEXTOOLS_API_KEY="..."   # free DEXTools API key
python -m bd_master token-discovery --persist
```

CoinMarketCap query overrides:

```bash
python -m bd_master token-discovery --cmc-query "stablecoin" --cmc-query "payment"
```

Sources and plan limits checked against provider documentation on 30 December
2026: CoinMarketCap Basic plan and commercial terms
(https://coinmarketcap.com/api/faq/ and https://coinmarketcap.com/api/pricing/),
CoinGecko licensing
(https://support.coingecko.com/articles/1043089972-what-are-the-differences-between-commercial-and-custom-licenses)
and DEXTools API Free tier (https://api-portal-dev.dextools.io/pricing).


## Market-gap prospecting (new)

Every discovered token candidate now receives a `market_gap_assessment`. The
initial heuristics flag large circulating market cap with low reported 24-hour
turnover, low DEX pool liquidity relative to circulating market cap, and high
reported volume relative to pool liquidity. These flags suggest which BD Master
service may be relevant; they do not establish service need or company-level
need. FDV is never substituted for circulating market cap. Missing data stays
missing. All assessments remain unreviewed and have no qualification effect.
See [market-gap prospecting](market-gap-prospecting.md) for thresholds and
limitations.
