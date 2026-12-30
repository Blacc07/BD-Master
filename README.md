# BD Master

BD Master is an evidence-first prospect discovery and qualification system for two independent markets:

1. **Market Making & HFT**
2. **Crypto Payment Infrastructure**

The system is designed for a $0/month enrichment budget. Its target workflow is autonomous discovery, source verification, metric analysis, qualification, scoring, and internal submission. Current limitation: discovery and research candidates remain unreviewed; qualification currently requires explicitly reviewed, fresh evidence and commercial metrics. For Crypto Payments, product/infrastructure disclosure is not treated as proof of payment activity: the `payment_activity` metric requires a separately reviewed claim from an external source domain; live transaction measurement remains an outstanding adapter requirement. Fully autonomous evidence verification is not yet production-ready. Human review must never be replaced by invented company facts, people, roles, emails, metrics, or source evidence.

## Zero-budget operating policy

BD Master is designed to run at $0/month using open-source Python, SQLite, GnuPG AES-256, GitHub public-repository workflows and first-party/public research sources. The first release is a manually dispatched batch application, not an always-on hosted SaaS service. It does not require a VPS, paid database, paid enrichment API or Microsoft Entra tenant. The reviewer API remains disabled in this profile. See [the zero-budget operating model](docs/zero-budget-operating-model.md) for cost guardrails, backup boundaries and deferred capabilities.

## Principles

- Preserve source URLs, retrieval timestamps, evidence excerpts, and provenance.
- Separate discovery, identity verification, hard eligibility, commercial scoring, evidence confidence, and internal submission.
- Reject or flag records when required evidence is absent or contradictory.
- Deduplicate companies while retaining multiple service opportunities.
- Automatically submit only prospects that pass identity, all mandatory checks, evidence-confidence, and commercial thresholds; never initiate outreach automatically.
- Keep an auditable decision history.
- Use free/public sources and adapters only; no paid enrichment dependencies.

## Architecture

- `discovery`: independent RSS/Atom discovery pipelines and explicit human review.
- `qualification`: hard eligibility gates and explicit statuses.
- `scoring`: transparent, explainable score components.
- `sources`: provenance records and adapter contracts.
- `deduplication`: conservative company identity matching.
- `database`: SQLite persistence for signals, companies, evidence, opportunities, contacts, and audit events.
- `exports`: CSV output.
- `tests`: acceptance tests for core rules and review safeguards.

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

## Run discovery

The dual-pipeline discovery and reviewed-evidence evaluation workflow is currently **manual-only**. It is configured to encrypt SQLite state with GPG/AES-256 and persist only ciphertext on a separate `bd-master-state` branch; because this repository is public, the ciphertext and encrypted Actions artifacts are publicly downloadable and are protected by encryption, not access control. Before the workflow can run, pre-create the `production-state` GitHub Actions environment, restrict it to `main`, and set `BD_MASTER_PRODUCTION_STATE_KEY` as an environment secret (not a repository-level secret). Follow [the encrypted-state restore drill](docs/encrypted-state-restore-drill.md) before sustained use. The workflow fails closed if the secret is absent or decryption fails. This provides persistent encrypted state without committing plaintext prospect data, but it is not an independent backup. Keep an encrypted offline recovery copy and complete a tested restore procedure before sustained use. Do not enable a schedule until those controls and the live acceptance gates are verified. The feed-health and live-smoke workflows are also manual-only pending acceptance.

To run locally, run both pipelines and persist newly discovered signals to SQLite:

```bash
python -m bd_master --db bd_master.sqlite3
```

Run one pipeline:

```bash
python -m bd_master --pipeline crypto_payments --db bd_master.sqlite3
python -m bd_master --pipeline market_making_hft --db bd_master.sqlite3
```

Preview without persistence (does not create or modify the database):

```bash
python -m bd_master discover --dry-run
```

Signals are stored with source/feed URL, article URL, publisher, publication date, matched terms, and observed timestamp. Repeated runs are idempotent. The default review state is `NEW`.


## Multi-chain crypto research

The initial 13-network research CLI supports public token-profile discovery and exact-address DEX snapshots. These commands are read-only; dry-run does not open the database, and market observations do not automatically qualify companies or create buyer intent. Snapshot collection also supports an optional SQLite-backed provider quota gate that reserves request capacity before outbound calls and fails closed when a configured limit is exhausted. See the [multi-chain architecture diagram](docs/multichain-architecture.md), [multi-chain CLI guide](docs/multichain-cli.md), and [provider integration matrix](docs/multichain-provider-integration-matrix.md) for data boundaries, actual network coverage and limitations.

## Service-specific prospect queue

After company identity and evidence have been reviewed, list prospects matched to the three sellable services independently of the legacy company-activity qualification:

```bash
python -m bd_master service-prospects --db bd_master.sqlite3
python -m bd_master service-prospects --pipeline market_making_hft --db bd_master.sqlite3
python -m bd_master service-prospects --pipeline crypto_payments --db bd_master.sqlite3
python -m bd_master service-prospects --export-csv exports/service-prospects.csv --db bd_master.sqlite3
python -m bd_master service-prospects --research-contacts --max-contact-companies 10 --export-csv exports/service-prospects.csv --db bd_master.sqlite3
```

This queue requires identity-verified companies and protected, fresh, source-attributed evidence. It can identify market-making and HFT buyers from explicit partner requests or infrastructure-hiring signals, CEX/DEX liquidity needs, and crypto-payment integration buyers without requiring a company to already operate as a market maker, HFT firm or crypto-payment provider. It emits one durable opportunity per service type: HFT and market-making are separate opportunities under the HFT & Market Making service line, alongside CEX/DEX liquidity and crypto-payment integration. One deduplicated company can therefore have up to four distinct evidence-backed opportunity types. Running the command upserts records into `service_prospect_opportunities`, preserves first-seen time, updates last-seen time and appends audit events for first discovery and material refreshes. Add `--research-contacts` to inspect one same-site team/leadership page for up to ten companies per run; only explicit Person JSON-LD candidates are saved, unreviewed, for authenticated analyst approval. Existing contacts/candidates are not repeatedly fetched. CSV export produces one CRM row per service opportunity type with its pitch brief, evidence-backed metrics, approved contacts and pending candidate-review details. A published role is not proof of buying authority. All records remain analyst-review candidates: `submission_eligible=false` and `outreach_authorized=false`; no outreach is sent.

The configured feeds are split by pipeline and now include buyer-intent searches: liquidity-provider requests, thin market depth, token launches/listings and CEX/DEX expansion for liquidity management; crypto-payment integration intent, cross-border payments, merchant checkout and stablecoin settlement for payment infrastructure. Existing HFT/electronic-trading and payments industry feeds remain supplementary discovery sources. Google News RSS is experimental because its query-feed endpoint is undocumented. Crypto Briefing's RSS feed is disabled because the publisher has announced that RSS is being retired. Feed availability is checked by a read-only GitHub Actions workflow that is currently manual-only.

## Production release ownership and acceptance

The build is **not production-ready** until all externally owned configuration and evidence gates are closed. Use the [production owner handoff](docs/production-owner-handoff.md) as the authoritative owner-by-owner checklist and evidence pack, and [production acceptance](docs/production-acceptance.md) as the release decision record. Unknown, unrun, partial, or unapproved gates mean NO-GO. Do not enable the reviewer API, schedules, or external actions to bypass those gates.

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

**Automation boundary:** This engine and persistence path are implemented, but live adapters that independently retrieve and normalize token/contract verification, exchange liquidity/order-book data, payment activity, funding, and buying signals are still required before BD Master can autonomously move every discovered signal all the way to a decision. Until those adapters exist, structured input must come from a trusted source adapter or operator; the engine does not pretend that this data collection is already complete.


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

The result is marked `UNREVIEWED` and has no qualification effect. A reviewer must assess the exact page text, then add a concise verbatim excerpt with the appropriate pipeline claim using the `evidence add` command. For public decision-makers, inspect official team/leadership pages and add only names and roles actually shown there with the `contact add` command. Never infer email addresses or treat a person's presence as buying intent.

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


## Owner-ready lead handoff (CSV and JSON Lines)

BD Master can export qualified submissions and service-fit prospect candidates as CSV or JSON Lines. JSON Lines preserves nested evidence, contact candidates, score breakdowns and service recommendations as native JSON fields, one opportunity per line, for downstream CRM or owner-notification automation.

```bash
python -m bd_master submissions --export-jsonl out/qualified-leads.jsonl
python -m bd_master service-prospects --pipeline market_making_hft --export-jsonl out/hft-prospects.jsonl
python -m bd_master service-prospects --pipeline crypto_payments --export-jsonl out/payment-prospects.jsonl
python -m bd_master submissions --export-csv out/qualified-leads.csv
```

Exports do not send outreach or grant outreach authorization. Qualified submissions and review-required service prospects remain distinct. See the [OpenOutreach reference review](docs/open-source-reference-review.md) for the repository inspection, licensing notes and architectural decisions.


### One-command lead run

Use the bounded lead-run command to discover, research, assemble service-fit prospects, optionally research public decision-maker candidates, and export both review-required prospects and already-qualified submissions:

```bash
python -m bd_master lead-run --pipeline market_making_hft --research-contacts \
  --export-prospects-jsonl out/hft-prospects.jsonl \
  --export-qualified-jsonl out/hft-qualified.jsonl

python -m bd_master lead-run --pipeline crypto_payments --research-contacts \
  --export-prospects-jsonl out/payment-prospects.jsonl \
  --export-qualified-jsonl out/payment-qualified.jsonl
```

The command persists research and candidate records, but keeps qualified submissions separate from review-required service-fit candidates. It never sends outreach. Use `--fail-on-error` to return a non-zero exit when a discovery, research, or contact stage reports errors.


### Filter the owner handoff by opportunity type

The two research pipelines can each produce distinct opportunity types. Use
`--opportunity-type` to export one type at a time without merging multiple
mandates belonging to the same company:

```bash
python -m bd_master service-prospects --pipeline market_making_hft --opportunity-type hft --research-contacts --export-jsonl out/hft.jsonl
python -m bd_master service-prospects --pipeline market_making_hft --opportunity-type market_making --research-contacts --export-jsonl out/market-making.jsonl
python -m bd_master service-prospects --pipeline market_making_hft --opportunity-type cex_dex_liquidity --research-contacts --export-jsonl out/cex-dex-liquidity.jsonl
python -m bd_master service-prospects --pipeline crypto_payments --opportunity-type crypto_payments_integration --research-contacts --export-jsonl out/crypto-payments.jsonl
```

The same filter is available on `lead-run`. It limits the prospect queue and
prospect export only; qualified submissions remain pipeline-scoped and are
never relabelled as a different opportunity type. Each record retains its own
evidence, score, buyer-role routing and review status. This is a reporting and
handoff filter, not a qualification shortcut.
