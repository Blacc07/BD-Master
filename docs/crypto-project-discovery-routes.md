# Crypto project and token discovery routes

**Purpose:** discover newly visible projects, newly created pools, token listings and promotion signals for market-making research. This is an input layer for research, not a buyer list.

## Live code routes

| Route | Implemented capability | Coverage / access | Interpretation |
|---|---|---|---|
| DEX Screener | Latest token profiles, latest boosts, top boosts; existing exact-address pair snapshots | Public endpoints; 13 configured priority network slugs | Profile/boost visibility is promotional discovery only. Not proof of market quality or buying intent. |
| GeckoTerminal | New pools and optional trending pools, pool address, base/quote token IDs, pool creation time, reserve and reported 24h volume | Public beta API; 12 configured priority networks. Hyperliquid is excluded and uses its native perp data route. Approximately 10 calls/minute; default max 3 networks per invocation | Pool discovery is not a complete token directory. Pool creation/visibility does not establish issuer ownership or commercial need. |
| Google News RSS site/domain queries | CoinGecko, CoinMarketCap, DEXTools, DEX Screener and GeckoTerminal new-listing/pool announcements, plus multi-chain TGE announcements | Public RSS search feeds; query results depend on indexing and publisher coverage | Article signals only; company/domain extraction and first-party verification remain required. |

### Commands

DEX Screener's latest token profile and promotion feeds (all 13 supported network identifiers):

```bash
python -m bd_master multichain discover --network-ids \
  eip155:1 solana eip155:56 eip155:8453 eip155:42161 \
  eip155:137 tron eip155:43114 ton sui aptos eip155:10 hyperliquid
```

GeckoTerminal new pools (default: max three networks per request; use repeated small batches to respect its public rate limit):

```bash
python -m bd_master multichain pool-discover --network-ids eip155:1 solana eip155:8453
python -m bd_master multichain pool-discover --network-ids eip155:42161 eip155:56 eip155:137 --include-trending
```

News/listing announcements:

```bash
python -m bd_master discover --pipeline market_making_hft
```

All three routes are discovery only. They do not create a qualified company or grant outreach permission.

## Platform API access decisions

### CoinGecko

The CoinGecko Demo API requires an API key, even though its Demo tier is free. The documented `/coins/list` route returns the active coin directory, not a purpose-built recent-listings feed. No credential has been supplied, so BD Master uses public indexed listing/news routes and GeckoTerminal's no-key public API instead. A future authenticated Demo adapter must remain opt-in and record the current plan quota and data licence before activation.

References:
- https://docs.coingecko.com/demo/reference/coins-list
- https://docs.coingecko.com/reference/endpoint-overview
- https://www.coingecko.com/en/api

### CoinMarketCap

CoinMarketCap documents a keyless public API subset, including a latest-listings endpoint. Its dedicated `/v1/cryptocurrency/listings/new` route is documented for Startup and higher plans, not the free Basic plan. The keyless latest-listings route is not the same as a guaranteed new-listing feed. No paid or authenticated CMC dependency is introduced. Current implementation uses the platform's public indexed listing announcements as a discovery signal.

References:
- https://coinmarketcap.com/api/documentation/pro-api-reference/cryptocurrency
- https://coinmarketcap.com/api/faq/

### DEXTools

DEXTools is included as a public discovery/research destination via indexed pages and announcements. An optional Free-tier hot-pairs adapter is implemented, but it is disabled by default and requires `DEXTOOLS_API_KEY` plus the explicit `--enable-dextools-api` flag. Do not scrape around login, subscription or access controls. Keep the adapter disabled until its current Free-tier quota, attribution, data retention and commercial-use terms are confirmed for BD Master's intended internal prospecting and exports.

### DEX Screener

The public profile/boost endpoints are already integrated. The token-pairs endpoint is used only after a specific chain and token address are known. The adapter keeps these separate: candidate discovery does not silently become a market observation or a company qualification.

Reference:
- https://docs.dexscreener.com/api/reference

### GeckoTerminal

The public API provides `/networks/{network}/new_pools` and `/networks/{network}/trending_pools`. It is beta, cached for roughly one minute and rate-limited (the public documentation currently says approximately 10 calls/minute; newer support material says 30, so BD Master uses the lower limit). The adapter is deliberately bounded and defaults to three networks per invocation. It is disabled by default in `token-discovery` and the production batch until API-specific commercial-use terms are confirmed; explicit opt-in is required.

References:
- https://api.geckoterminal.com/docs/index.html
- https://docs.coingecko.com/docs/endpoint-showcase

## Qualification boundary (mandatory)

1. New listing, profile, boost, TGE article or pool creation = **discovery signal only**.
2. Resolve the exact chain and contract/asset identifier. Ticker/symbol alone is never identity.
3. Obtain independent market observations (DEX/CEX) and first-party project/issuer evidence.
4. Verify the official website and project-to-token ownership relationship.
5. Assess the live-market, activity, plausible service need and ability-to-pay requirements.
6. Find a relevant public decision-maker/contact route.
7. Configured market-gap weaknesses automatically qualify a token/market prospect without analyst approval. A company-level prospect is emitted only after first-party token-to-company attribution. Formal buyer-mandate submissions remain a separate status with their own pipeline-specific evidence checks; this distinction does not block automatic business-weakness prospect qualification.

Promotion activity, paid boosts, trending ranks, newly created pools, TVL and raw transaction counts must not independently increase a prospect's commercial qualification score. Missing metrics remain unknown, not zero. Conflicting sources remain visible.

## Remaining gaps

- CoinGecko authenticated Demo API adapter: deliberately not implemented because the free Demo plan does not include commercial rights; paid commercial tiers violate the $0 policy.
- CoinMarketCap dedicated new-listings endpoint: not available on the documented free Basic plan; the optional Basic DEX search adapter is opt-in and is not a new-listings feed.
- DEXTools Free-tier hot-pairs adapter: implemented but disabled by default pending explicit operator acceptance of current terms and quota.
- Platform website crawling: not implemented; BD Master does not bypass authentication, paywalls, CAPTCHAs or access controls.
- GeckoTerminal does not list Hyperliquid; Hyperliquid perp discovery remains a separate native market-data route.


## Token-to-market research queue (new)

The `multichain research` command now joins DEX Screener's latest token profile/boost candidates to exact-address pair lookups. It returns one JSON research bundle per bounded candidate, including:
- exact chain slug and token address from the discovery record;
- pair-level DEX observations returned for that exact address;
- observed pair count and distinct venue count;
- highest individual-pool reported liquidity and 24h volume (not summed);
- official-link candidates surfaced by the discovery source;
- explicit identity verification and commercial qualification gaps;
- source failures as UNAVAILABLE/unknown, never fabricated zeroes.

Run:

```bash
python -m bd_master multichain research --network-ids \
  eip155:1 solana eip155:56 eip155:8453 eip155:42161 \
  eip155:137 tron eip155:43114 ton sui aptos eip155:10 \
  --max-candidates 20
```

Hyperliquid is accepted in the same discovery command but its perpetual-market data remains on its separate native adapter; it is not treated as a GeckoTerminal pool network.

**Important:** this is an enriched review queue, not a qualified lead export. Token profile/boost metadata and DEX pair metrics cannot prove issuer ownership, that a website belongs to the issuer, company buying intent, commercial capacity or decision-maker identity. The output deliberately sets identity to UNVERIFIED and commercial status to NOT_QUALIFIED. The existing hard qualification engine and its reviewed evidence gates are unchanged. First-party exact-address company attribution must close identity gaps before a company prospect is emitted. This is an evidence requirement, not a human approval gate: objective market-gap thresholds can automatically qualify token-level prospects. Buyer intent remains a separate claim.


## First-party identity and public leadership research (new)

For each bounded DEX Screener token candidate, the research command now considers at most one candidate-provided HTTPS website link (only link types explicitly labelled website/web/official/homepage). It performs one bounded homepage fetch using the existing first-party fetcher's protections: public-host validation, pinned HTTPS connection, same-site redirects, a 1 MB response limit and safe text extraction.

The homepage's same-domain Schema.org Organization records are extracted as identity candidates. Explicit Schema.org Person records with both a name and job title are returned as public decision-maker candidates. Page title and a short text excerpt are retained with the retrieval timestamp.

All these records remain UNREVIEWED, are not persisted, and have no qualification effect. A candidate-provided website is not proof of token issuer ownership; a Schema.org Person record does not prove current employment or buying authority. No email is guessed, no contact is persisted, and no outreach is sent. Malformed, non-HTTPS, credential-bearing or nonstandard-port website URLs are skipped. A failed fetch is reported as unavailable, not as evidence that a project is illegitimate.


### Bounded commercial-page research expansion

The same-site first-party stage now indexes only the candidate's homepage and fetches a small, explicit set of links discovered there:
- issuer asset registry / supported-token pages;
- leadership / executive / team pages (up to two);
- market-making / liquidity / trading-services pages;
- crypto payment / merchant / settlement pages.

This is capped at five fetched pages per candidate including the homepage, with no recursive crawling. Each observation retains the URL, title, retrieval timestamp, short text excerpt and page category. Public Person records from fetched leadership pages are added to the unreviewed decision-maker candidate list and deduplicated by name, role and source URL.

These pages help distinguish a token project from an operating issuer and surface relevant business lines or public buying-signal language. They do not prove token issuer ownership, operational activity, current employment, buying authority, ability to pay or customer intent. All observations remain unreviewed, unpersisted and have no qualification effect. Human-reviewed evidence capture and the existing qualification engine remain mandatory.


### First-party commercial claim review candidates

The bounded page research stage now passes fetched first-party page observations through the existing conservative wording verifier for both service lines. It extracts explicit, non-negated phrases matching existing market-making/HFT and crypto-payments claim patterns, including buying signals and service-fit disclosures. Each result retains the page URL, category, timestamp and excerpt and is labelled `UNREVIEWED_FIRST_PARTY_DISCLOSURE`.

This is a research aid only: first-party marketing language is not independent corroboration, proof of actual demand, operational usage, financial capacity or authority. The records are not persisted as approved evidence and have `qualification_effect=NONE`. Existing evidence review, independent corroboration and hard qualification gates remain unchanged.


### Service-aligned public contact routing

Public people extracted from the candidate's first-party homepage and bounded leadership pages are now ranked independently for HFT/market-making and crypto-payment infrastructure using the existing published-role matching rules. Results preserve the person's source attribution and published role, and are labelled with role-alignment rationale. This only helps a reviewer find the most relevant public contact; it does not establish current employment, decision authority, willingness to buy or qualification eligibility. No email discovery or outreach is performed.


### Review-ready prospect dossier output

Each researched token candidate now receives a `BD_MASTER_PROSPECT_RESEARCH_DOSSIER` packet. It consolidates exact chain/token identity, per-pool DEX observations, first-party page observations, service-aligned public contacts, commercial claim review candidates, explicit evidence checks and outstanding requirements.

Market observations preserve provider, venue, measurement period, units and source URL when supplied. Missing values remain null. Pool-level liquidity and volume are not summed into token-wide totals. The dossier explicitly marks issuer ownership, independent buying signals, commercial capacity and independent corroboration as unproven unless separately verified. All observations remain unreviewed and have no qualification effect.

The dossier is a handoff/review artifact only: `qualification_usable=false`, `submission_created=false`, and `outreach_performed=false`. It does not bypass the reviewed-evidence repository, hard qualification checks or human approval.


### Four opportunity-specific public-contact routes

The public-contact stage now keeps four separate role-alignment lists:
- HFT: founders/executives, CIO/CTO, heads of trading/execution/quant and trading-infrastructure leadership.
- Market making: founders/executives, COO, heads of liquidity/markets, market structure, listings, tokenomics, treasury and ecosystem leadership.
- CEX/DEX liquidity management: a dedicated list for liquidity operations, market structure, listings, exchange partnerships, treasury and DEX/ecosystem leadership.
- Crypto payment infrastructure: roles matched by the existing payment-service buyer-role catalogue.

These lists are generated from source-attributed public names and published roles only. A high role match is not a verified decision-maker relationship or buying authority. The three sellable service lines remain unchanged; CEX/DEX liquidity management is a distinct opportunity type under the existing market-making qualification pipeline.


### Owner-ready research dossier export

The `multichain research` command can now export its generated prospect dossiers as JSON Lines without changing their review-only status:

```bash
bd-master multichain research --network-ids eip155:1 solana eip155:56 eip155:8453 eip155:42161 eip155:137 tron eip155:43114 ton sui aptos eip155:10 hyperliquid --max-candidates 20 --export-dossiers-jsonl output/prospect-dossiers.jsonl
```

Each line is one source-attributed dossier containing exact chain/token identity, DEX observations, first-party page observations, commercial claim candidates, public contact routing and explicit reviewer next steps. Unknown metrics remain null. Export refuses dossiers marked as qualification-usable or otherwise promoted out of the research-only state. The export is a handoff/review artifact, not a qualified-lead submission and not an outreach action.


### Dossier service routing and evidence traceability

Prospect dossiers now consume the canonical HFT public-contact route emitted by the research stage (while retaining the legacy short-key alias for compatibility). Market-making/HFT and crypto-payment infrastructure are represented as separate service-opportunity review sections. Each section reports first-party disclosure counts and role-aligned public-contact presence while explicitly leaving issuer ownership, independent buying signals, commercial capacity and independent corroboration unverified.

First-party commercial claim excerpts are also copied into the dossier's evidence-observation list with pipeline, source URL and retrieval timestamp. They remain marked unreviewed, non-independent and qualification-neutral. This closes a traceability gap between a detected commercial phrase and the review packet without turning a website claim into an approved lead.


### External publication corroboration candidates for discovered tokens

Each token research run now reads a bounded sample (up to 12 enabled feeds) from the existing public RSS configuration once, rather than refetching feeds for every token. For a candidate with a discovered official HTTPS website, RSS items are considered only when their title or summary explicitly mentions the candidate/project name or official domain. Matching items are assessed using the existing source-provenance and activity-language matcher and attached to that token's dossier as external corroboration candidates.

The results retain publisher, article URL, title, summary, publication/retrieval context, matched claims and source-relationship warnings. A different publisher domain is not treated as proof of editorial independence. Feed matches remain `UNREVIEWED`, `qualification_usable=false`, and `qualification_effect=NONE`; they do not create evidence, metrics, companies, scores or submissions. A full article fetch and human review are still required before any external claim can be approved.


## Provider access and commercial-use guardrails — 31 Dec 2026

This is a bounded documentation check, not legal advice or the operator's acceptance of provider terms. Provider terms and quotas can change.

- **DEX Screener:** its [API Terms](https://docs.dexscreener.com/api/api-terms-and-conditions) permit commercial and non-commercial use subject to restrictions, including no directly competing product and no unauthorized third-party access or resale. The [API reference](https://docs.dexscreener.com/api/reference) currently documents 60 requests/minute for token-profile endpoints and 300 requests/minute for pair/token endpoints. BD Master keeps requests bounded and does not redistribute raw API access.
- **GeckoTerminal:** the [public API docs](https://api.geckoterminal.com/docs/index.html) describe a beta API and approximately 10 calls/minute; newer support material states 30, so BD Master uses the lower limit. The website terms separately refer to API Terms of Service; the API-specific commercial-use terms have not been independently reviewed. GeckoTerminal is therefore disabled by default in unified lead-run and the production batch; only explicit opt-in after API-specific terms review is permitted.
- **CoinGecko:** its [licensing FAQ](https://support.coingecko.com/articles/1043089972-what-are-the-differences-between-commercial-and-custom-licenses) says the free Demo API plan does not include commercial rights. BD Master does not use that API; paid commercial tiers are excluded by the $0 policy.
- **CoinMarketCap:** the optional Basic DEX token-search adapter is implemented but disabled by default. It requires `CMC_API_KEY` and `--enable-cmc-api`; it is not the dedicated new-listings endpoint. Current [commercial API terms](https://coinmarketcap.com/legal/pro-api-terms-commercial/) impose product-scope and redistribution restrictions. Use only after the operator confirms the free Basic licence covers the intended internal prospecting and derived exports.
- **DEXTools:** the optional Free-tier hot-pairs adapter is implemented but disabled by default. It requires `DEXTOOLS_API_KEY` and `--enable-dextools-api`. Keep it disabled until its current free-tier quota, attribution, retention and commercial-use terms are accepted.

**Production rule:** public accessibility, free quotas and passing smoke tests do not establish commercial-use permission. Optional providers remain off unless the operator has accepted the current terms. No paid plan, paid API or credit-card trial is permitted under the $0 policy.
