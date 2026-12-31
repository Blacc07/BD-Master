# BD Master

BD Master is a zero-cost, evidence-first B2B lead-generation and research system for crypto, Web3 and fintech companies.

It supports three service lines and four distinct opportunity types:

1. **HFT** — high-frequency and low-latency trading activity.
2. **Market making** — observable market-making activity and measurable market-quality conditions.
3. **CEX/DEX liquidity management** — liquidity activity and venue/pool-level conditions.
4. **Crypto payment integration** — operating payment and checkout platforms with merchant/B2B use cases.

## Product workflow

**Discover projects → inspect observable market/product activity → identify measurable weaknesses or service-fit hypotheses → retain source-backed evidence → produce reviewable prospects.**

BD Master does not require a company to announce that it wants a provider. It does not search for or score external buyer intent, RFPs, tenders or vendor selection. Do not manufacture need from generic signals.

For market making and liquidity management, market weakness must be supported by actual metrics. A token's 24-hour volume alone is not proof of weak liquidity. Pool metrics remain scoped to the exact pool; they are not project-wide turnover. For HFT, token or exchange activity alone does not prove the company operates an HFT desk. HFT-specific independent company-account and trading-activity verification remains mandatory.

For crypto-payment integration, first identify an operating payment/checkout platform and merchant or B2B context. Existing crypto-payment providers are distinguished from integration prospects. If crypto support is not found in a bounded page review, record only that it was not observed in the pages reviewed; that is not proof the capability is absent.

The system is designed for a $0/month enrichment budget. It uses configured free/public discovery sources, official company research and read-only market observations. No company facts, people, roles, emails, metrics or source evidence may be invented.

## Zero-budget operating policy

BD Master is designed to run at $0/month using open-source Python, SQLite, GnuPG AES-256, GitHub public-repository workflows and first-party/public research sources. The first release is a scheduled, hostless batch application: every two hours it enriches up to 20 projects from a persistent discovery basket. It is not an always-on hosted SaaS service. It does not require a VPS, paid database, paid enrichment API or Microsoft Entra tenant. The reviewer API remains disabled in this profile. See [the zero-budget operating model](docs/zero-budget-operating-model.md) for cost guardrails, backup boundaries and deferred capabilities.

## Principles

- Preserve source URLs, retrieval timestamps, evidence excerpts and provenance.
- Separate discovery, company/token identity, measured market conditions, service-fit hypotheses, qualification and scoring.
- Reject or flag records when required evidence is absent, stale, contradictory or misattributed.
- Deduplicate companies while retaining multiple service opportunities.
- Keep unknown and unavailable information explicit; never invent missing metrics.
- Preserve HFT-specific independent verification and separate CEX/DEX liquidity activity from market-quality weakness.
- Use free/public sources and adapters only; no paid enrichment dependencies.
- Never send outreach, execute trades, hold custody or execute payments.

## Lead-generation-only scope

BD Master is a prospect discovery and research tool only. The owner performs all outreach manually outside the system. See [lead-generation-only operating scope](docs/lead-generation-only.md) for the qualified-lead workflow, zero-cost research boundary and command sequence.

## Architecture

- `discovery`: RSS/Atom, web-search and token/pool discovery routes with source provenance and safe candidate states.
- `qualification`: deterministic evidence gates and explicit statuses.
- `scoring`: transparent, explainable service-fit score components.
- `sources`: provenance records and adapter contracts.
- `deduplication`: conservative company identity matching.
- `database`: SQLite persistence for signals, companies, evidence, opportunities, contacts and audit events.
- `exports`: CSV/JSONL output.
- `tests`: acceptance tests for qualification, evidence, provider boundaries and recovery safeguards.

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

## Run discovery

Daily Discovery runs on a two-hour schedule from `main` and can also be dispatched manually. Each run claims at most 20 pending projects from the persistent SQLite basket; when the basket is empty, it refills through the configured discovery routes. SQLite state is encrypted with GPG/AES-256 and only ciphertext is persisted on the separate `bd-master-state` branch. Because this repository is public, ciphertext and encrypted Actions artifacts are publicly downloadable and are protected by encryption, not access control. Follow [the encrypted-state restore drill](docs/encrypted-state-restore-drill.md), keep an encrypted offline recovery copy and complete a tested restore procedure. The schedule does not enable outreach, trading, custody, payment execution or the reviewer API.

Run the local discovery cycle:

```bash
python -m bd_master --db bd_master.sqlite3
```

Run one pipeline:

```bash
python -m bd_master --pipeline market_making_hft --db bd_master.sqlite3
python -m bd_master --pipeline crypto_payments --db bd_master.sqlite3
```

Preview without persistence:

```bash
python -m bd_master discover --dry-run
```

## Service-specific prospect queue

List evidence-backed service-fit candidates:

```bash
python -m bd_master service-prospects --db bd_master.sqlite3
python -m bd_master service-prospects --pipeline market_making_hft --db bd_master.sqlite3
python -m bd_master service-prospects --pipeline crypto_payments --db bd_master.sqlite3
python -m bd_master service-prospects --export-csv exports/service-prospects.csv --db bd_master.sqlite3
python -m bd_master service-prospects --research-contacts --max-contact-companies 10 --export-csv exports/service-prospects.csv --db bd_master.sqlite3
```

HFT and market making are separate opportunity types. CEX/DEX liquidity management is also distinct. A company can have more than one service opportunity when each has its own evidence. The queue retains source URLs, excerpts, observation times, identity attribution, metric provenance and review status. Contact research is bounded and saves only unreviewed public candidates. `outreach_authorized=false`; no outreach is sent.

## Founder, decision-maker and public contact research

```bash
python -m bd_master commercial-intelligence research-people COMPANY_ID --max-pages 5
python -m bd_master commercial-intelligence person-history "profile:https://www.linkedin.com/in/example" --db bd_master.sqlite3
python -m bd_master commercial-intelligence research-people COMPANY_ID --service crypto-payment-infrastructure
python -m bd_master commercial-intelligence people-list COMPANY_ID --db bd_master.sqlite3
python -m bd_master commercial-intelligence contact-discover COMPANY_ID
python -m bd_master commercial-intelligence contact-list COMPANY_ID
python -m bd_master commercial-intelligence github-research COMPANY_ID
```

People and contact records remain unreviewed until admitted through the authenticated evidence-review workflow. A public role is not proof of decision authority. No email patterns are guessed, no mailboxes are probed and no outreach is sent.

Configured feeds surface market, token, liquidity and payment-platform activity. Procurement/RFP/vendor-selection feeds are not part of the product. Google News RSS is experimental because its query-feed endpoint is undocumented; unavailable feeds are reported as unavailable, not converted to empty activity. Crypto Briefing's RSS feed remains disabled because the publisher announced its retirement.

## Production release ownership and acceptance

The build is **not production-ready** until all externally owned configuration and evidence gates are closed. Use the [production owner handoff](docs/production-owner-handoff.md) as the authoritative owner-by-owner checklist and evidence pack, and [production acceptance](docs/production-acceptance.md) as the release decision record. Unknown, unrun, partial, or unapproved gates mean NO-GO. The approved two-hour discovery schedule is bounded to 20-project enrichment batches and does not bypass any remaining release gates. Do not enable the reviewer API or external actions.

## Legacy CLI review mutations disabled

Legacy CLI commands that mutate reviewer-controlled state (signal review/promotion, evidence creation/review, manual qualification, contact creation/review, commercial metric creation/review, and first-party verification review) now fail closed. A supplied `--actor`, `--reviewer`, or local GitHub CLI login is not an Entra-authenticated reviewer session and cannot authorize a protected mutation. Read-only queue/list/export commands remain available. The authenticated reviewer HTTP service must be deployed and configured before reviewer mutations can resume. The service remains disabled by default; use the [reviewer API deployment runbook](deploy/README.md) and [authorization architecture](docs/reviewer-authorization-architecture.md), and do not activate it until the production acceptance gates pass.

## Optional manual review and legacy promotion path

Human review is a controlled, separately authenticated exception path. Legacy CLI mutation commands are disabled; reviewer mutations must use the Entra-authenticated API and persisted maker-checker requests. A discovery signal is **not** itself a verified company or qualified opportunity. Promotion requires attributable first-party evidence and creates only a `REVIEW_REQUIRED` opportunity.

Review states are separate from company decision statuses:

- `NEW`
- `IN_REVIEW`
- `PROMOTED_TO_COMPANY`
- `DISMISSED`

Promotion and state changes are written to the audit log. Promoted signals cannot be silently reclassified or re-promoted.

## Review queue commands

Read-only queue operations remain available:

```bash
python -m bd_master review --db bd_master.sqlite3 list --state NEW
python -m bd_master review --db bd_master.sqlite3 export review-queue.csv --state NEW
```

Signal state changes and promotions are not available through the legacy CLI. Use the protected reviewer API. Maker/checker actions first create an immutable request at `POST /v1/review-requests`; a distinct reviewer approves or rejects it at `POST /v1/review-requests/{request_id}/decision`. The API derives both identities from Entra access tokens and the persisted request, not caller-supplied reviewer labels.

## Evidence capture and qualification

Evidence is pipeline-scoped so crypto-payment evidence cannot satisfy HFT gates, or vice versa. Human-reviewed evidence and commercial metric writes must be attributable and auditable.

Legacy CLI commands for direct evidence creation, manual opportunity qualification, reviewed metric creation, payment-claim review, and public-contact review fail closed. The protected API currently supports signal review and maker/checker requests for pipeline-scoped evidence creation, promotion, first-party verification review, HFT independent-evidence review, and public-contact candidate review. The enumerated evidence, metric, first-party payment-claim, HFT corroboration, first-party verification, contact, and signal-promotion review operations now use persisted maker-checker requests. Crypto-payment external corroboration candidates can establish `payment_activity` only through the protected maker-checker workflow, with exact first-party amount/unit/period matching, independent publisher confirmation, and a confirmed publication date. Legacy direct repository methods remain compatibility surfaces and must never be exposed outside the protected API; the legacy CLI mutation handlers fail closed.

For Market Making & HFT, the claim labels include `market_making_or_hft_activity` and `institutional_or_professional_presence`. For Crypto Payments, use `crypto_payment_product_or_infrastructure` and `business_customer_or_merchant_focus`. Exclusion claims (`retail_only_signal`, `consumer_only_signal`, `unsupported_entity`) cause rejection when supported by recorded evidence.

Qualification is deterministic and auditable. It only evaluates evidence assigned to the selected pipeline. A score is informational and cannot override missing evidence or a hard exclusion. Legacy evidence records are migrated with no pipeline assignment and are not used to pass either pipeline's gates.

## Autonomous qualification (Version 1.1)

The autonomous decision engine is the normal decision path. It evaluates structured results supplied by research and metric adapters; it does not guess facts from article headlines or unstructured text. The three service opportunities use service-specific matching and separate commercial scoring dimensions within their two research pipelines.

### Decision outcomes

| Outcome | Meaning |
| --- | --- |
| `QUALIFIED_HIGH` | All mandatory gates pass, confidence is at least 75, and opportunity score is at least 75. Automatically eligible for internal submission. |
| `QUALIFIED_MEDIUM` | All mandatory gates pass, confidence is at least 75, and opportunity score is 55–74. Automatically eligible for internal submission. |
| `MONITOR` | Legitimate candidate with an unconfirmed issue or commercial score below the medium threshold. Not submitted. |
| `REJECTED` | Definitive identity invalidity or definitive hard-gate failure. |
| `EXCLUDE` | Identity or required evidence is unknown, confidence is below 75, or retries are exhausted. This is not a fraud finding. |
| `RETRY` | A required source is temporarily unavailable; retry up to three times before exclusion. |

Identity is a separate gate. A high commercial score cannot compensate for unknown or failed identity. A failure is rejected only when marked definitive; an unconfirmed failure is monitored. Unknown checks never pass.

### Scoring

Commercial opportunity is scored independently from evidence confidence. HFT & Market Making and CEX/DEX Liquidity Management use the market-making/HFT evidence boundary, with separate service-specific claims and metric floors. Crypto Payment Infrastructure uses operational maturity, crypto-payment fit, expansion/adoption, payment activity where independently verified, and ability to pay. The configured weights are visible in `src/bd_master/qualification/decision.py`.

Confidence is an internal 0–100 heuristic based on recorded source reliability (55%), mandatory-check completeness (25%), and independent source-domain breadth (20%). These are operating thresholds, not statistically calibrated probabilities. Confidence below 75 blocks submission; 75–89 and 90–100 are both eligible only when every other gate passes. The score breakdown and component calculations are persisted.

Every commercial metric must include its numeric value, HTTPS source URL, observation timestamp, and calculation method. Its URL must also appear in the candidate's recorded evidence. Every evidence item stores its exact excerpt, source reliability, and observation timestamp. Missing metrics are omitted, not imputed; less than 60% of the configured metric weight yields monitoring rather than a fabricated score.

### Run the autonomous decision engine

Create a JSON input file for a company already in the local company database. Example structure:

```json
{
  "company_id": "COMPANY_ID",
  "pipeline": "market_making_hft",
  "identity_status": "VERIFIED",
  "hard_checks": {
    "token_or_entity_identity_verified": "PASS",
    "active_market_activity": "PASS",
    "professional_market_presence": "PASS",
    "commercial_capacity": "PASS"
  },
  "commercial_metrics": {
    "liquidity_and_trading_activity": {
      "value": 82,
      "source_url": "https://example.com/about",
      "observed_at": "2026-12-22T10:00:00+00:00",
      "method": "30-day median normalized against the configured peer set"
    }
  },
  "evidence": [
    {
      "source_name": "Official company website",
      "source_url": "https://example.com/about",
      "observed_at": "2026-12-22T10:00:00+00:00",
      "excerpt": "Exact source excerpt supporting the relevant claim.",
      "source_reliability": 0.95,
      "claim": "professional market presence"
    }
  ],
  "retry_count": 0,
  "unavailable_sources": []
}
```

Run and persist the decision:

```bash
python -m bd_master decide candidate.json --db bd_master.sqlite3
```

List the latest internally submitted prospects:

```bash
python -m bd_master submissions --db bd_master.sqlite3
python -m bd_master submissions --db bd_master.sqlite3 --pipeline crypto_payments
```

Each decision is stored as an immutable snapshot with source excerpts, metric provenance, score breakdowns, rationale, timestamps, and an audit event. Only the latest decision for a company/pipeline appears in submissions; a later exclusion or rejection removes its older qualified submission from the current list. This is internal lead submission only—not an email, message, or external outreach action.

**Automation boundary:** This engine and persistence path are implemented, but live adapters that independently retrieve and normalize token/contract verification, exchange liquidity/order-book data, payment activity, funding, and market-quality evidence are still required before BD Master can autonomously move every discovered signal all the way to a decision. Until those adapters exist, structured input must come from a trusted source adapter or operator; the engine does not pretend that this data collection is already complete.


## EVM token-transfer research (observation only)

A read-only EVM adapter can collect ERC-20 `Transfer` logs for an explicitly supplied token contract and bounded block interval. It checks the RPC chain ID and caps each request at 2,000 blocks, 5,000 logs, a 10-second default timeout, and a 2 MB response. A free shared PublicNode Ethereum endpoint is documented, but public RPC service is best-effort and rate-limited; callers can configure another HTTPS JSON-RPC endpoint.

See `docs/evm-transfer-research.md` for usage and limitations. The adapter output is explicitly `qualification_usable: false`: raw transfers do not prove a token is a stablecoin, wallet ownership, merchant acceptance, payment intent, revenue, or payment adoption. Token decimals and labels are caller-supplied metadata. Do not populate `payment_activity` from these observations. Company-wallet attribution and independent payment-use evidence remain separate requirements.


## Company-wallet attribution and payment-use evidence

`src/bd_master/sources/company_wallet_evidence.py` validates candidate first-party disclosures. Wallet evidence requires an exact EVM address in an excerpt hosted on the supplied official company domain, plus chain ID, page title, source URL, and timezone-aware observation time. Crypto-payment disclosure evidence is recorded separately and requires explicit crypto/stablecoin payment acceptance or settlement language.

Both outputs are explicitly non-qualifying candidates. A first-party wallet mention does not prove exclusive control or beneficial ownership; a payment-product statement does not prove that the feature is live, used by customers, or linked to that wallet. Neither can populate payment activity or merchant adoption metrics. See `docs/company-wallet-evidence.md`.

## Public decision-maker records

Add a professional contact only after confirming the person's name and role on a public source page:

```bash
python -m bd_master contact --db bd_master.sqlite3 add COMPANY_ID \\
  --full-name "Alex Example" \\
  --role "Head of Trading" \\
  --source-url "https://example.com/team" \\
  --actor "reviewer"
python -m bd_master contact --db bd_master.sqlite3 list COMPANY_ID
```

An email is optional and must only be supplied when that exact email is explicitly published at the cited source URL. The system does not guess email formats, infer private contact details, or automate outreach. Contacts are deduplicated and changes are audited.

## Decision statuses

- `QUALIFIED`: all mandatory gates pass with sufficient evidence.
- `REVIEW_REQUIRED`: potentially relevant, but evidence or interpretation needs a human.
- `REJECTED`: a hard exclusion applies.
- `MONITOR`: relevant signal, but not currently actionable.
- `DUPLICATE`: same underlying company as an existing canonical record.

## Safety and data quality

A prospect is not qualified merely because a search result mentions a keyword. Every positive decision must be traceable to evidence. Contact details are stored only when publicly published and source-attributed. No guessing or automated unsolicited outreach.


## First-party company research

Use the research command to inspect a single page that you explicitly supply from the company's official HTTPS domain. The fetcher is deliberately narrow: no search-engine scraping, broad crawling, login, or off-domain redirects. It checks that the host resolves to public IP space, uses a short timeout and 1 MB response cap, and returns extracted page text with the exact final URL and retrieval timestamp. It does not create evidence or qualify a company automatically.

Inspect official company, product, institutional, team, or leadership pages:

```bash
python -m bd_master research COMPANY_ID fetch \\
  --url "https://example.com/company" --purpose company
python -m bd_master research COMPANY_ID fetch \\
  --url "https://example.com/products/payments" --purpose product
python -m bd_master research COMPANY_ID fetch \\
  --url "https://example.com/team" --purpose team
```

The result is marked `UNREVIEWED` and has no qualification effect. A reviewer must assess the exact page text, then add a concise verbatim excerpt with the appropriate pipeline claim using the `evidence add` command. For public decision-makers, inspect official team/leadership pages and add only names and roles actually shown there with the `contact add` command. Never infer email addresses or treat a person's presence as proof of decision authority.

### HFT independent corroboration review

HFT qualification requires two separate external evidence claims: verified control of the company's exchange account and verified company trading activity. Merely inserting an external URL with one of those claim labels is insufficient. Each record must receive a separate, immutable review attestation through the authenticated GitHub CLI account. The reviewer must confirm the exact company, the specific claim, and the publisher's independence; the source must be HTTPS and outside the company's official domain. The two claims must also come from distinct source groups.

Add the evidence record, then explicitly review that exact source:

```bash
python -m bd_master evidence add COMPANY_ID \
  --pipeline market_making_hft \
  --source-name "Exchange account registry" \
  --source-url "https://registry.example/company/account" \
  --claim company_exchange_account_control \
  --excerpt "Exact excerpt establishing the company's exchange-account control." \
  --confidence 0.95 \
  --actor "$(gh api user --jq .login)"

python -m bd_master evidence review-independent COMPANY_ID \
  --pipeline market_making_hft \
  --claim company_exchange_account_control \
  --source-url "https://registry.example/company/account" \
  --confirm-company-attribution \
  --confirm-claim-attribution \
  --confirm-source-independence \
  --notes "Explain how the registry independently establishes this company's account control."
```

Repeat with a separate publisher for `verified_company_trading_activity`. Do not approve an item unless the underlying source directly establishes the claim. Exchange-wide market observations and first-party company statements cannot substitute for either attestation. Review records are append-only; an incorrect review requires a new evidence record and review rather than editing the old decision.


## Wallet-to-transfer activity research (candidate only)

`src/bd_master/sources/payment_activity_research.py` joins an exact wallet address disclosed on a supplied official company domain to bounded ERC-20 transfer observations for the same EVM chain and exact token contract. It validates provenance and block bounds, deduplicates logs, and reports transfer counts relative to the disclosed address, distinct counterparty addresses, and raw integer amounts.

The output is always `ATTRIBUTED_WALLET_TRANSFER_ACTIVITY_CANDIDATE` and `qualification_usable: false`. It does not prove wallet ownership, payment intent, customer identity, merchant adoption, revenue, payment volume, or stablecoin status. Inbound/outbound means direction relative to the disclosed address only. The current adapter has no block timestamps, so daily activity buckets are not inferred. An empty bounded query is not evidence that no payments occurred. A separate payment-use disclosure is not automatically linked to the wallet or transactions. See `docs/payment-activity-research.md`.


## EVM timestamps and token metadata

The EVM transfer adapter now enriches transfer logs with UTC block timestamps by retrieving each distinct block header and matching its hash to the log's block hash. Enrichment is bounded to 200 distinct block lookups per query (split ranges when exceeded) and can be disabled explicitly. The adapter also offers `fetch_token_metadata(exact_contract)`, which reads contract-reported `name()`, `symbol()`, and `decimals()` using `eth_call`. These values are not certified token identity and do not prove stablecoin status, reserves, issuer identity, or fiat backing. The wallet activity integration can produce UTC daily buckets only when all retained transfers carry verified block timestamps. All outputs remain non-qualifying; see `docs/evm-transfer-research.md`.


## Stablecoin issuer and reserve evidence

The bounded stablecoin evidence checker in src/bd_master/sources/stablecoin_evidence.py compares a supplied issuer asset disclosure, an independent reserve-report reference, and issuer redemption terms against the same exact EVM chain and contract. It checks source-domain separation, timestamps, report-period freshness, and exact excerpt references. It does not crawl or authenticate the documents, verify reserves or solvency, or establish legal redemption rights. Its strongest result is ASSESSMENT_SUPPORTED, never verified stablecoin status; all results remain qualification_usable: false. Missing or stale evidence is UNKNOWN or incomplete, not fraud. See docs/stablecoin-evidence.md.


## First-party stablecoin page integration

The stablecoin page-evidence integration converts explicitly fetched first-party page observations into issuer, reserve-report, and redemption evidence candidates. It uses exact asset-name/chain/contract references and keeps backing classification UNKNOWN unless explicitly supplied. It does not discover URLs or crawl websites; the bounded first-party fetcher remains responsible for network safety. Results remain unreviewed and qualification_usable=false. See docs/stablecoin-page-evidence.md.


## Official research-page discovery

The first-party research CLI can inspect exactly one homepage on a company's recorded official website and return same-site candidate links for issuer asset registries, reserve/transparency reports, and redemption terms. Run `python -m bd_master research COMPANY_ID discover-links`. Then explicitly fetch a selected URL with `research COMPANY_ID fetch --url ... --purpose issuer_asset_registry|reserve_transparency|redemption`. This is a one-page link index, not a crawler: external links are excluded, candidate pages are not fetched automatically, and outputs have no qualification effect. See `docs/official-page-discovery.md`.


## Bounded automatic first-party research fetch

For a company with a verified official website recorded in the database, BD Master can automatically index one homepage and fetch a small number of likely stablecoin research pages:

```bash
python -m bd_master.research.batch COMPANY_ID --db bd_master.sqlite3 \
  --max-per-category 1 --min-match-score 1
```

This fetches at most one top-ranked candidate for each of the issuer asset registry, reserve/transparency, and redemption categories. Candidate ranking uses homepage link text and URL-path keywords only. Fetches remain limited to same-site HTTPS pages, standard ports, 1 MB per page, and 12 seconds per request. It does not recursively crawl, follow candidate-page links, persist observations, infer report details, or qualify companies. Successful observations are explicitly `UNREVIEWED`; failed candidates are reported independently and are not treated as invalid companies. See `docs/official-page-discovery.md`.


## Persisted first-party research

The bounded first-party research batch now saves successful page observations by default. Records retain the company, page category, source URL, title, extracted text and retrieval timestamp in a separate `research_page_observations` table, with audit events. They remain `UNREVIEWED` and are excluded from qualification evidence.

```bash
python -m bd_master.research.batch COMPANY_ID --db bd_master.sqlite3
python -m bd_master research COMPANY_ID pages --db bd_master.sqlite3
python -m bd_master research COMPANY_ID pages --purpose reserve_transparency --db bd_master.sqlite3
```

Use `--no-persist` on the batch command to run a fetch-only pass. See `docs/official-page-discovery.md`.


## Assess stored stablecoin page observations

After first-party pages are stored, build a conservative assessment candidate using exact observation IDs and the exact EVM token identity:

```bash
python -m bd_master.research.stablecoin_assessment candidate.json --db bd_master.sqlite3
```

The input JSON identifies the company, exact asset name, chain ID, token contract, and stored issuer page ID (optionally a redemption page ID). The tool checks the source excerpts for the exact references and outputs an assessment candidate only. It does not authenticate the issuer, prove stablecoin backing, or affect qualification scores. Independent reserve reports are deliberately excluded from this same-site workflow. See `docs/official-page-discovery.md`.


## Analyst reviewer identity

Commands that record an analyst decision (signal review/promotion, first-party verification review, HFT article review, payment-claim review, reviewed-metric entry, and public-contact candidate review) resolve the reviewer from the authenticated GitHub CLI session using `gh api user`. A supplied `--reviewer` or `--actor` value, where accepted for compatibility, is only checked against that verified GitHub login; it is never used as the identity source.

Before making an analyst decision, install GitHub CLI and authenticate the intended human account:

```bash
gh auth login
gh auth status
```

If GitHub CLI is missing, unauthenticated, or the supplied label differs from the verified login, the review command fails closed. This is a CLI-level identity binding, not a complete multi-user authorization service: repository methods can still be called directly by trusted Python code, and anyone with unrestricted database-file access can bypass application-level controls. Production deployment must run reviews through a controlled service identity boundary, restrict direct database access, enforce reviewer roles, and retain independently protected audit backups.


## Activity-based service-fit qualification

A token launch, exchange listing, job vacancy, partnership or provider announcement is an activity clue, not proof of a market-quality weakness or service fit. Require source-attributed company identity, relevant activity and the appropriate supporting evidence before promoting a candidate.

- **HFT:** explicit first-party HFT/low-latency activity plus independent company exchange-account-control and trading-activity evidence from distinct sources.
- **Market making and CEX/DEX liquidity management:** exact asset, pair, venue and pool observations. First-party claims and turnover ratios are triage context; a separate reviewed market-quality metric is required before service-fit promotion.
- **Crypto payment integration:** an operating payment/checkout platform with merchant or B2B context. Existing crypto-payment providers are kept distinct. Not observing crypto support in reviewed pages is not proof that support is absent.
- **Token market-gap observations:** configured market-data thresholds create human-review research candidates only. Verify persistence, executable depth, spreads, slippage, pool scope and issuer/company attribution before treating a candidate as a service opportunity.

Generic hiring, token launch/listing, market expansion, provider-side marketing or a company merely describing its product do not establish a service weakness by themselves. Missing market/product evidence remains unknown; do not infer a gap.

## Multi-chain crypto research

The initial 13-network research CLI supports public token-profile discovery and exact-address DEX snapshots. These commands are read-only; dry-run does not open the database, and market observations remain source-attributed review artifacts and do not automatically qualify companies. Snapshot collection also supports an optional SQLite-backed provider quota gate that reserves request capacity before outbound calls and fails closed when a configured limit is exhausted. See the [multi-chain architecture diagram](docs/multichain-architecture.md), [multi-chain CLI guide](docs/multichain-cli.md), and [provider integration matrix](docs/multichain-provider-integration-matrix.md) for data boundaries, actual network coverage and limitations.


## Owner-ready lead handoff (CSV and JSON Lines)

BD Master exports qualified submissions and service-fit prospect candidates separately. JSON Lines preserves nested evidence, contact candidates, score breakdowns and service recommendations, one opportunity per line.

```bash
python -m bd_master submissions --export-jsonl out/qualified-leads.jsonl
python -m bd_master service-prospects --pipeline market_making_hft --export-jsonl out/hft-prospects.jsonl
python -m bd_master service-prospects --pipeline crypto_payments --export-jsonl out/payment-prospects.jsonl
python -m bd_master lead-run --pipeline market_making_hft --research-contacts \
  --export-prospects-jsonl out/hft-prospects.jsonl \
  --export-qualified-jsonl out/hft-qualified.jsonl
python -m bd_master lead-run --pipeline crypto_payments --research-contacts \
  --export-prospects-jsonl out/payment-prospects.jsonl \
  --export-qualified-jsonl out/payment-qualified.jsonl
```

The lead-run command persists bounded research and owner-handoff candidates. Qualified submissions remain separate from review-required service-fit prospects. It never sends outreach. Use --opportunity-type to filter the prospect handoff by HFT, market making, CEX/DEX liquidity or crypto-payment integration; this is a reporting filter, not a qualification shortcut.

