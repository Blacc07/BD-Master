# Public data adapters (v1)

BD Master uses read-only public endpoints. These adapters collect observations;
they do not independently identify companies, infer token ownership, assign
commercial scores, or qualify prospects.

## Binance public spot market data

~~~python
from bd_master.sources.public_market_data import BinanceSpotMarketDataAdapter

# Supply only an exact symbol already attributed to the candidate by evidence.
snapshot = BinanceSpotMarketDataAdapter().fetch_snapshot("BTCUSDT")
~~~

The adapter requests:
- GET /api/v3/ticker/24hr?symbol=... for exchange-reported rolling 24-hour
  last price, base volume, quote volume, and trade count.
- GET /api/v3/depth?symbol=...&limit=100 for a bounded order-book snapshot.

It calculates top-of-book spread in basis points, best-level quote notionals,
and summed quote notional across the returned bid/ask levels. These are
exchange-symbol observations, not company-specific trading metrics. A symbol
must first be attributed to the candidate through independent evidence.
The adapter never searches for symbols or guesses ticker aliases.

## DefiLlama stablecoin supply context

DefiLlamaStablecoinContextAdapter.fetch_latest_context() retrieves the latest
aggregate stablecoin supply value from the public stablecoin chart endpoint.
This is broad market context only. It is explicitly marked
qualification_usable: false and must never populate the Crypto Payments
payment_activity metric. Stablecoin supply is not transaction volume,
merchant payment volume, or proof of customer adoption.

## Reliability and failure handling

- No API key, account, trading permission, or paid service is used.
- Requests use a 10-second timeout and a 2 MB response ceiling.
- Non-JSON, malformed, oversized, invalid, or unavailable responses fail
  closed with PublicDataUnavailable; callers should record the source failure
  and follow the existing bounded retry policy.
- Each observation includes a source URL and observation timestamp.
- The adapters do not convert raw market observations into the qualification
  engine's 0–100 commercial metric scale. A separately documented scoring
  method and evidence-to-company attribution are required before that step.

## Still not implemented

This increment does not yet provide:
- company-to-token/contract attribution or verified contract identity;
- a cross-exchange liquidity view;
- historical time-window aggregation or manipulation/wash-trading detection;
- on-chain payment/merchant transaction measurement;
- funding, team, or public buying-signal extraction;
- end-to-end discovery-signal to company to adapter to decision orchestration.

These are explicit integration gaps, not assumed capabilities.

## Company-specific commercial adapter contract (research-only)

The optional provider-neutral contract in `bd_master.sources.commercial`
accepts typed observations with an exact company ID, pipeline, dimension,
structured value, source name/group, HTTPS source URL, exact excerpt, and
timezone-aware observation time. The bounded runner validates company and
pipeline attribution, rejects duplicate dimension/source records, isolates
provider errors per company, and reports failures as `UNAVAILABLE` rather
than converting them to zero values.

The orchestration integration is deliberately report-only:
- adapter calls are bounded by the cycle's `max_research_companies` limit;
- observations are not persisted as evidence or commercial metrics;
- observations do not enter qualification, scoring, or internal submissions;
- adapter-supplied attribution cannot mark an observation qualification-usable;
- no provider is configured by default (`NOT_CONFIGURED`).

This is an adapter interface and safety boundary, **not a live commercial data
source**. A provider must be implemented and reviewed independently before
it can be configured. Do not add credentials or enable provider calls in
production as part of this interface-only increment.

### Minimum evidence requirements before a provider can be accepted

**HFT / liquidity**
- A public exchange symbol, company press release, or aggregate order book is
  not proof that the company owns or controls an exchange account.
- Account-control evidence must independently link the legal company identity
  to the exact exchange account or an authoritative account registry.
- Trading-activity evidence must independently establish actual activity by
  that same company-controlled account over a defined, timestamped window.
- Account control and trading activity require distinct external source groups.
- Exchange-wide order-book and trade observations remain market context. They
  may only be associated with the company after the independent attribution
  requirements above are satisfied; they are not themselves proof of company
  activity or HFT/market-making.

**Crypto payments**
- A payment-product page establishes product fit only, not live customer usage.
- Payment activity must come from an independently attributable merchant,
  processor, settlement, or transaction record that links the company (or
  verified merchant account) to actual commercial payment use.
- Raw token transfers, wallet mentions, token supply, and exchange volume do
  not establish merchant acceptance, payment intent, revenue, or adoption.
- Any derived metric must state its measurement window, units, coverage,
  source limitations, and reproducible calculation method.

**Shared provider acceptance**
- Read-only access; documented source terms and permitted use.
- Explicit company/entity attribution method and known false-positive modes.
- HTTPS-only transport with validated redirects, DNS/IP protections against
  SSRF, bounded response size/timeouts, content-type checks, rate limits, and
  bounded retries for transient failures only.
- Exact source URL, retrieval/observation timestamps, source group, excerpt or
  auditable record reference, and explicit `UNKNOWN`/`UNAVAILABLE` states.
- Sanitized fixtures for valid, ambiguous, stale, conflicting, empty, and
  unavailable responses, plus controlled read-only smoke tests.
- No metric or qualification integration until a separate reviewed promotion
  path and acceptance tests prove provenance, freshness, units, and idempotency.

The current interface does not implement these provider-specific checks and
must not be represented as satisfying them. The source-specific gaps below
remain open until an actual provider is selected, implemented, and tested.


## Source feasibility decision — 2026-12-25

This section records a source-level feasibility assessment. It does not authorize
credentials, live provider calls, or qualification changes.

| Source/interface | What it can establish | What it cannot establish alone | Decision |
|---|---|---|---|
| Binance public Spot market endpoints | Exchange-wide symbol prices, depth, and aggregate market activity | Legal-entity ownership of an account, company trading history, or HFT activity | Keep as non-qualifying market context |
| Binance signed account endpoints (`USER_DATA`) | For an authenticated account, account information, account UID, orders, and account trade history | That the authenticated account belongs to the prospect legal entity; nor that activity is HFT/market-making | Candidate only for prospect-authorized, read-only evidence collection plus independent legal-entity/account binding |
| Nigeria CAC Beneficial Ownership Register | Searchable persons with significant control / beneficial-ownership information for Nigerian entities | Exchange-account control, trading, merchant processing, or payment volume | Useful identity/control-chain corroboration only; not commercial activity evidence |
| Adyen merchant/platform APIs | Authenticated access to the merchant/platform account scope represented by configured credentials; platform integrations can manage linked merchant accounts and legal-entity resources | Arbitrary third-party prospect transaction data without the relevant merchant/platform authorization and account scope | Candidate only where the prospect or authorized platform operator grants appropriately scoped read-only access |
| Public company disclosures and official company pages | First-party statements, legal identity clues, product fit, and disclosed partnerships | Independent confirmation of account control or actual transaction activity | Retain as first-party research; never treat as independent external verification |

### Evidence-based go/no-go

**HFT / liquidity — no-go for anonymous public-source qualification.**
The official Binance API documentation classifies public market data separately
from signed `USER_DATA` endpoints. Account information and `myTrades` require
an API key and signed request. Therefore the existing public market adapter
cannot be extended into company-specific account/trading evidence by inference.
A viable path requires prospect-authorized, least-privilege read-only access
and a separate, independently verifiable binding between the exchange account
and the legal entity. The evidence package must identify the account, cover a
defined timestamped trading window, and preserve source provenance. A trade
history alone does not establish HFT or market-making; that classification
needs an explicit, reviewed methodology and sufficient evidence.

**Crypto Payments — no-go for arbitrary prospect transaction lookups.**
Payment processor credentials are scoped to the merchant/company/platform
account that created or granted them. Adyen's documentation states that API
credentials are created and managed in the Customer Area and that account
scope determines which company or merchant accounts are accessible. This
supports an authorized merchant integration path, not public lookup of a
prospect's private payment activity. A viable path requires prospect-authorized
read-only processor access or independently auditable settlement/processor
records, plus verified mapping of the merchant account to the legal entity.
Product pages, payment-method listings, wallet transfers, and aggregate token
data remain product-fit or context signals, not proof of actual payment use.

**Nigeria identity enrichment.**
The CAC Beneficial Ownership Register describes a search facility for Persons
with Significant Control and beneficial ownership. It can strengthen legal
entity and ownership-chain resolution where a matching record is available.
It does not fill either pipeline's commercial-activity gap and must not be
promoted into HFT or payment metrics.

### Implementation decision

- Do not build a scraper for private exchange or payment data and do not seek
  credentials for prospects without their explicit authorization.
- Do not add Binance public market data, CAC PSC records, first-party
  disclosures, or Adyen product/account metadata as company trading/payment
  metrics.
- Keep the current adapters report-only and non-qualifying.
- Prioritize a documented, consent-based evidence intake contract: legal
  entity identity, provider/account identity, authorization scope, read-only
  permissions, timestamped activity export/API response, coverage window,
  integrity/provenance metadata, and independent reviewer approval.
- Before any provider is configured, perform provider-specific terms review,
  security review, sanitized fixture tests, redirect/SSRF validation, bounded
  read-only smoke tests, and an explicit revocation/retention procedure.

**Result:** no no-cost anonymous public source identified in this assessment
can independently prove company-controlled exchange trading or private
merchant payment activity. The current commercial-provider gap remains open;
this is a deliberate evidence limitation, not a reason to weaken qualification.


## Commercial observation dimension contract — 2026-12-25

The report-only commercial adapter now rejects dimensions outside the selected pipeline's approved observation vocabulary before an observation can enter the cycle report:

- HFT / liquidity: `liquidity_and_trading_activity`, `market_quality_need`, `professional_maturity`, `buying_signals`, `ability_to_pay`.
- Crypto Payments: `operational_maturity`, `payment_activity`, `expansion_and_adoption`, `crypto_payment_fit`, `ability_to_pay`, plus the research-only `reported_customer_count` field.

A dimension valid for one pipeline is invalid for the other. Every qualification scoring dimension must be present in the corresponding observation allowlist; additional explicitly named research-only fields may be accepted for reporting but are not scoring dimensions. This is schema validation only: observations remain unverified, report-only, unpersisted, and unusable for qualification until a separately authorized review workflow promotes evidence and metrics. No live provider has been configured by this change.


### Commercial adapter dispatcher limits and data minimization — 2026-12-25

The research-only dispatcher now enforces hard per-cycle input limits independently of its caller: at most 10 adapters with safe identifier labels, 50 distinct companies, the supported pipeline set without duplicates, and at most 1,000 provider calls per invocation, 100 observations per provider call, and 1,000 observations total per invocation. Each provider receives an immutable minimal identity mapping containing only `company_id` and, when present, `name` and `website`; arbitrary repository fields, credentials, and operator metadata are not forwarded. Invalid or over-budget inputs fail before any provider call. Provider observations remain non-persistent and have no qualification effect.

Security regressions cover provider data minimization, immutable adapter inputs, over-limit company fan-out, duplicate company IDs, duplicate pipeline values, oversized observation batches, and sanitized provider exceptions. These limits reduce accidental fan-out and disclosure; they do not replace provider-specific rate limits, authorization, terms review, SSRF controls, or independent security review.

Provider exception messages are treated as untrusted input. The dispatcher redacts the message for every exception raised by an adapter, including one raised using the public `CommercialAdapterError` class; only dispatcher-generated validation failures may include their fixed contract reason. This prevents a provider from bypassing log redaction by choosing a particular exception type.

Adapter labels are constrained to short alphanumeric identifiers with only `_`, `-`, and `.` separators. Free-form labels are rejected before any provider call so configuration text cannot be used as a secondary secret-disclosure channel in reports.

The validated adapter label is snapshotted before any provider call and reused in every report record. The dispatcher does not re-read a mutable adapter `name` property after validation. A regression exercises a changing property and confirms the safe validated label is the only value reported.

Commercial observations are also rejected if source URLs contain credential-bearing query or fragment parameter names (including generic `token` and `key`) (`api_key`, `access_token`, `refresh_token`, `client_secret`, `secret`, `password`, or `authorization`), or if source name/group/excerpt text contains common bearer/basic-token or key/secret assignment patterns. This is a conservative leak-prevention check, not a complete secret scanner; providers must never return credentials in provenance fields.

Before company records are shared with a commercial adapter, any supplied website must be a credential-free standard-port HTTPS URL. URLs containing user information, nonstandard ports, or credential-bearing query/fragment parameters are rejected before provider execution. This protects the provider boundary from secrets accidentally embedded in a stored company URL.

The dispatcher also snapshots each validated provider callable before execution rather than looking the method up again later. This prevents a mutable/dynamic adapter property from swapping the implementation after its interface has passed validation. A regression verifies the method property is read exactly once.

The same credential checks apply recursively to structured observation values: credential-named fields (for example `api_key`, `access_token`, `client_secret`, `private_key`, `signing_key`, or `password`) and strings containing common bearer/basic-token or key/secret assignment patterns are rejected before the observation can be reported.

An orchestration-level regression now exercises the commercial adapter hook through a full dry-run cycle. It verifies that the provider receives the selected pipeline and minimal company identity, the observation appears in the research report, and no qualification decision, persistence, or submission effect is created.

Source URL length is checked against the provenance limit before URL parsing or query/fragment inspection, preventing oversized provider-controlled URL strings from consuming unbounded parser work.

Both company websites and commercial observation source URLs reject raw whitespace, control characters, and backslashes before parsing. Callers must supply unambiguous standard URLs (percent-encode legitimate path characters); this avoids parser/browser disagreement around malformed URL forms.

The pipeline-specific commercial observation allowlist is immutable at runtime, preventing accidental mutation of the accepted dimensions after module initialization.

A real-SQLite orchestration regression now runs with `persist=True` and `evaluate_reviewed=True` while a stub provider returns a commercial observation and no reviewed evidence/metrics exist. The observation remains report-only: no evidence or metric row is created, no qualification decision is made, and no submission is produced.

The first-party HTML parser treats JSON-LD as untrusted page content. Publication-date extraction now uses an iterative traversal with a 10,000-node work ceiling and a 100-date output ceiling; deeply nested JSON-LD that exceeds the JSON parser's recursion limit is ignored rather than crashing the page-inspection cycle.

The first-party HTTP fetcher now applies the same pre-DNS URL hygiene: bounded URL length, HTTPS/default port, no userinfo, no raw whitespace/control/backslash characters, and no credential-bearing query or fragment parameters (including generic `token` and `key`). These checks run before DNS resolution or network access, including for redirect targets and discovered candidate links.

First-party JSON-LD blocks that contain common credential-bearing field names or bearer/basic-token/key assignment patterns are omitted from the research report rather than stored as raw structured data. Publication dates from such a block are also ignored.


Credential filtering is applied consistently to first-party and commercial adapter inputs. The text detectors share the same expression, and the JSON-LD field denylist, first-party URL query denylist and commercial URL/provider-payload denylist are kept in parity by regression tests. URL validators decode at most three percent-encoding rounds and fail closed if further decoding remains possible; query/fragment keys are checked after decoding, including empty-valued compact credential names. JSON-LD is parsed before publication, inspected after Unicode escape decoding, and checked with an object-pairs hook before duplicate keys can be collapsed. Malformed, over-deep, over-bound or credential-contaminated JSON-LD blocks are omitted, including their publication dates.


**Duplicate JSON object keys:** the first-party JSON-LD object-pairs hook now rejects every duplicate key (including repeated publication metadata keys) before Python constructs a dictionary. This prevents last-value-wins ambiguity in structured source metadata, in addition to rejecting credential-bearing field names and values. The extractor drops the entire affected JSON-LD block and its publication dates. A regression covers conflicting duplicate `datePublished` keys.


Credential detection also inspects provider-controlled JSON object field names, not only field values and exact denylisted names. This prevents a credential assignment or bearer value embedded in an otherwise arbitrary JSON-LD or commercial-observation key from being serialized into research output. Regressions cover both first-party JSON-LD and commercial adapter payloads.


The field-name credential-material checks are recursive: nested JSON-LD objects and nested commercial observation mappings are inspected before structured content is accepted or serialized. Regression cases place credential assignments in nested object keys, not only top-level fields.


Commercial observation mapping keys are length-bounded before normalization or credential-pattern scanning. Oversized provider-controlled keys are rejected at the 64 KiB boundary, keeping validation work aligned with the payload's structural limits; a regression covers the boundary.


Credential field matching applies Unicode NFKC compatibility normalization and case folding before separator normalization. This blocks full-width and other compatibility-form spellings of sensitive names (for example, full-width `access_token`) across JSON-LD keys, commercial payload keys and URL query parameters. Regression coverage exercises first-party and commercial inputs.


The Unicode compatibility-form regression matrix also covers first-party URL query validation, confirming the same NFKC normalization is applied at the URL boundary as well as in JSON-LD and commercial observations.


Credential-material detection now applies Unicode NFKC compatibility normalization to free-text values before scanning, not just to field names. The same detector protects first-party page text, titles, metadata, links and structured JSON-LD strings, as well as commercial observation text, nested values and provenance. Regression cases include full-width credential assignments in page text, publication metadata and commercial observations.


First-party HTML extraction now performs a second credential scan across concatenated text-node fragments before returning page text or title. This catches credential syntax split by markup boundaries (for example, `to<b>ken=…</b>`) that cannot be recognized when each HTML text node is inspected independently. If the joined fragments contain credential-like material, that text/title field is omitted in full. Regression coverage includes ASCII and full-width split forms and confirms ordinary text is preserved.


Commercial observation identifiers are included in the credential-material boundary: `company_id` is now length-bounded and scanned using Unicode-normalized credential detection before it can be recorded. Regressions cover both ordinary and full-width credential assignments in this identifier field.


The HTML credential-splitting regression now exercises the parser end to end: it splits a credential assignment exactly at the `=` delimiter across separate inline elements in both page title and body text. Neither individual text node contains the complete credential pattern; the post-parse aggregate scan must reject both fields. The fixture includes ASCII and full-width Unicode forms.


Commercial adapter batch validation now caps each company's observation result at 100 records before per-record validation. The expected company identifier is independently length-bounded and checked for Unicode-normalized credential material at the validation boundary. Regression coverage verifies that 101 observations and a credential-bearing expected company ID are rejected.


First-party JSON-LD credential regression coverage has been extended to exercise Unicode compatibility characters in credential values, nested provider-controlled values, and bearer-token text. These cases verify that structured data is discarded before either publication-date extraction or evidence return; nested and encoded JSON-LD values do not bypass the same credential boundary applied to HTML prose and metadata.


First-party JSON-LD parsing now rejects non-standard JSON numeric constants (`NaN`, `Infinity`, `-Infinity`) and numeric values that overflow to non-finite floats (for example `1e999`). The parser uses strict finite-number hooks rather than Python's permissive default JSON extensions. Regression tests assert these blocks are discarded before structured data or publication dates are exposed.


The strict JSON-LD numeric parser also has a positive regression case: ordinary finite fractional and exponent-form numbers remain accepted, while non-standard constants and overflow values are rejected. This guards against turning the security check into an unnecessarily broad rejection of valid JSON-LD.
