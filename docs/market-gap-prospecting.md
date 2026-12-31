# Market-gap prospecting signals

BD Master attaches a candidate-only market-gap assessment to every normalized
public token discovery record. This is a prospecting hypothesis layer, not an
exact buying-intent detector. It identifies measurable market conditions that
may fit a service even when no public procurement request exists.

## Initial indicators

| Indicator | Initial threshold | Potential service |
|---|---:|---|
| Large circulating market cap, low 24-hour turnover | Market cap >= $10m and volume / market cap < 1% (medium below 3%) | Market making and liquidity |
| Low DEX pool liquidity relative to circulating market cap | Market cap >= $10m and pool liquidity / market cap < 0.5% (medium below 1%) | DEX liquidity management |
| High reported volume relative to pool liquidity | 24-hour pool volume / pool liquidity >= 5x | Liquidity depth and risk management |

These are initial research heuristics, not universal market-quality standards.
The first implementation uses provider-reported values and does not pretend
that DEX pair metrics represent the entire token market.

## Evidence and interpretation rules

- Circulating market cap is used only when the source supplies `market_cap_usd`. FDV is never silently substituted for market cap.
- A missing metric means the relevant ratio is not calculated.
- Every assessment records an automatic prospect decision: `AUTO_QUALIFIED_PROSPECT` when at least one configured threshold is met, otherwise `NOT_QUALIFIED`. No human review is required for this market-gap prospecting decision.
- The legacy token-candidate review metadata remains non-qualifying for the separate formal submission pipeline; the automated prospect decision is independently exposed and must not be confused with confirmed purchase intent.
- The token contract and project/company are not assumed to be the same legal entity. Verify token-to-project/company attribution using an official source before making a company-specific claim.
- When an exact DEX pool observation is available, the company prospect JSON and CSV carry its chain, contract, observation time, source URL, primary pair, pair count and aggregation policy as `market_gap_evidence`.
- A detected market gap is sufficient for BD Master's automated prospect qualification and service-fit routing. It is not proof of a buyer's budget, procurement process, or willingness to appoint an external provider; label it as a potential commercial opportunity.
- DEX volume and liquidity can be venue-specific, stale, manipulated, or incomplete. Corroborate across venues and time windows before prioritizing.
- The integrated token-discovery path performs exact chain + contract DEX pair lookups for up to 20 candidates by default (`--max-dex-market-candidates`, cap 50), round-robining across the 13 priority networks so one chain cannot consume the entire budget. It selects the highest-liquidity individual pool and records `dex_pool_liquidity_usd` / `dex_pool_volume_24h_usd` separately. It never sums pools and never treats one pool's volume as project-wide `volume_24h_usd`; CoinMarketCap DEX token-search volume/liquidity is also kept in separate DEX-aggregate fields. This keeps individual-pool, token-level DEX aggregate and project-wide market turnover distinct. `--skip-dex-market-research` is an explicit reduced-scope option.
- A high market cap with low volume is a lead hypothesis, not a diagnosis: low turnover may be normal for the asset, and reported market cap may be unreliable.


## CEX order-book enrichment

The token-discovery CLI accepts `--cex-orderbooks` to collect bounded, public,
read-only spot-book snapshots from Binance and Coinbase for up to 20 distinct
discovered token symbols. It records best bid/ask, mid-price, spread in basis
points, and combined bid/ask notional within 1% of mid. Matching snapshots are
attached to token candidates and the market-gap assessment is recomputed.

A wide spread (at least 100 bps) or combined displayed depth below $25,000
can create a CEX market-making/liquidity research signal only after the CEX
asset is mapped to the token by official contract/listing evidence. Current
automatic ticker matching is explicitly marked SYMBOL_ONLY_UNVERIFIED and is
retained as context only; it cannot qualify a prospect. Duplicate token symbols
are not attached. A single snapshot is not treated as persistent need: verify
venue mapping, persistence and executable depth. Unavailable books remain explicit errors;
they are not converted into zero depth. The adapter uses public endpoints only,
requires no API key, and never places orders.

## Automatic priority ranking

Every market-gap assessment includes an explainable 0–100 prospect-priority
score. Initial weights are signal severity (30), service fit (25), commercial
scale (15), evidence quality (15), freshness (10), and public contact
availability (5). Priority bands are HIGH (80–100), MEDIUM (60–79), and LOW
(below 60). Missing or invalid inputs receive zero points rather than being
guessed. The score is a sorting aid, not a buyer-intent claim. The score and
each component are included in `automated_prospect_decision`.

## Output

Each token candidate receives `market_gap_assessment`, including status,
individual signals, raw ratios and metrics used, observation time, priority
score, review state, qualification effect, and limitations. The token-discovery
CLI sorts automatic prospects by priority and reports qualification counts.
This qualifies a token/market candidate for prospecting, not a legal company or
confirmed buyer; company attribution still requires official-source evidence.

The same design should be extended with independent CEX order-book spread and
depth, multi-venue fragmentation, stablecoin/payment adoption indicators,
merchant payment rails, token unlock schedules, exchange listing changes, and
sustained time-series observations. Each extension must preserve source
provenance and distinguish market condition from actual buyer intent.

## Evidence-gated token-to-company attribution

Token discovery remains token-level until a first-party source explicitly links
a named company to the exact chain and full token contract/account address.
Names and tickers are never sufficient. Evidence pages must be hosted on the
company's official HTTPS domain, include the exact address and company name,
and describe a company role such as issuer, developer or operator. Foundation,
DAO, protocol and token labels are not collapsed into one legal entity.

An optional JSON array of evidence records can be supplied to the CLI:

```bash
python -m bd_master token-discovery --company-seeds companies.json --company-contacts --cex-orderbooks --output report.json
```

Each record contains the fields accepted by
`verify_token_company_attribution`: `company_name`, `official_website`,
`source_page_url`, `source_page_title`, `excerpt`, `observed_at`,
`chain_id`, and `token_address`. Records are attached only when the exact
chain and full address match exactly one discovered candidate. Ambiguous,
unmatched, ticker-only, malformed or non-first-party records are rejected and
reported. Candidates without verified evidence remain `UNVERIFIED`.

Attribution is not proof of beneficial ownership, buyer intent, or a mandate,
and has no qualification effect. It only permits the system to label the
company relationship with evidence and provenance; token market-gap signals
remain distinct from company-level commercial claims.


When `--company-contacts` is enabled, the primary token-discovery command
researches up to three official-domain pages for each uniquely attributed
company. It returns generic role email addresses, business phone links, actual
contact-form actions, and company social links (X, LinkedIn, Telegram and
Discord) that are explicitly published or linked by the official site.
Decision-maker discovery is not a prerequisite. Personal email addresses and
unlinked third-party social profiles are excluded. The contact report retains
source URL, excerpt, timestamp and verification status; channels remain
unreviewed and do not create buyer intent or qualification.

The primary `python -m bd_master token-discovery` command and dedicated
`python -m bd_master.token_discovery_cli` command now derive bounded attribution
research hypotheses automatically from discovered token names, exact chain and
address values, and explicit website links published in source metadata. A
project/token name is only a search seed, never a company identity claim. The
researcher still requires exact-address evidence and explicit issuer, developer
or operator language on the official domain before attaching an attribution.
Discovery-platform token URLs are never treated as official project websites.
Manually supplied `--company-seeds` remain available when a stronger company
name/domain hypothesis is known. Contact research is run only for companies with
a validated first-party attribution record, never for ticker-only candidates.


For optional manually supplied attribution research, `companies.json` is a JSON array of
company/token seed objects. Each object must supply
`company_name`, `official_website`, `chain_id`, and the full
`token_address`. The tool indexes the supplied company's official homepage,
fetches at most three linked issuer/asset-registry pages, and searches their
first-party text for the exact address, explicit company name and an explicit
issuer/developer/operator relationship. It attaches evidence only if the
chain/address identifies exactly one discovered token candidate. It does not
infer token identity from ticker, project name, or a third-party listing.

Example seed:

```json
[
  {
    "company_name": "Example Foundation",
    "official_website": "https://example.org",
    "chain_id": "ethereum",
    "token_address": "0x1111111111111111111111111111111111111111"
  }
]
```

A seed is a research instruction, not evidence. Fetch failures and no-match
results remain unverified. The automated crawler is bounded to official-domain
pages only, does not recurse, does not use paid services, and does not confirm
buyer intent. Contact discovery runs only after a first-party relationship is
verified.


## Unified company prospect output

The CLI now emits `company_prospects` alongside token candidates and raw
contact research. It aggregates a token's market-gap weaknesses and service
opportunities to a company only when a verified first-party token/company
attribution is present. It retains the evidence URL, title, excerpt, chain and
full token address, and includes the public contact channels found for that
company. Companies with verified attribution but no market-gap threshold are
retained as `ATTRIBUTED_COMPANY_RESEARCH_ONLY`; unverified ticker/name matches
are excluded entirely from company-level output.

A company can be an `AUTO_QUALIFIED_COMPANY_PROSPECT` without a named
decision-maker. Decision-maker discovery is not a hard gate. The report
explicitly states that purchase intent is unconfirmed, qualification effect is
NONE, and no outreach is sent. Company priority is inherited from the strongest
attributed token candidate; it is a prospecting rank, not a buyer probability.

### Export company prospects

The token-discovery command can export the attributed company-level view as CSV
for spreadsheet/CRM review (it does not send outreach or create CRM records):

```bash
python -m bd_master token-discovery \
  --company-contacts \
  --company-prospects-csv exports/company-prospects.csv \
  --output exports/token-research.json
```

The CSV contains company name and official website, prospect status and rank,
market-gap weaknesses, matched service opportunities, first-party attribution
evidence, and discovered public contact channels. Nested evidence and channel
records are JSON-encoded within their CSV cells so source URLs and provenance
are retained. Existing files are not replaced unless `--overwrite` is supplied.
Only companies with verified first-party token/company attribution appear in
the company CSV; token-only and unverified ticker matches remain excluded.

### Official crypto-payment provider and buyer research

For each first-party-attributed company, the primary token-discovery command
automatically inspects up to three same-site payment/integration pages (up to 50
companies per run). Use `--skip-company-payment-research` to disable this stage.
It separates:

- **Provider candidates:** explicit official-page wording that the company
  offers crypto payment processing, merchant acceptance, settlement, payouts,
  or payment infrastructure.
- **Potential buyer candidates:** explicit official-page wording that the
  company is evaluating/seeking/selecting crypto-payment providers, issuing an
  RFP, or planning an integration. Marketplace and cross-border payment context
  is retained as supporting fit evidence, not buyer intent by itself.

Run:

```bash
python -m bd_master token-discovery \
  --company-payment-research \
  --company-prospects-csv exports/company-prospects.csv \
  --output exports/token-research.json
```

The research uses the bounded first-party page fetcher and only pages on the
recorded official domain. Findings are unreviewed candidates; neither provider
language nor buyer-fit language changes qualification, purchase-intent state,
or ranking. Absence of payment wording is not evidence of a missing capability.
The company CSV includes provider/buyer flags and JSON-encoded source evidence.
