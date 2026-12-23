# Decisions from reviewed evidence

The `decide-reviewed` command bridges the existing reviewed-evidence store to
the deterministic qualification engine. It reads only records in the selected
company and pipeline's `evidence` table. RSS signals, identity/activity
candidates, first-party language assessments, and homepage observations are
not queried and cannot satisfy gates.

Identity is considered verified only when a stored
`company_identity_and_first_party_presence` evidence record points to the
recorded official HTTPS company domain. Pipeline hard checks require their
specific reviewed claim:

| Market Making & HFT | Required reviewed claim |
|---|---|
| Identity | `company_identity_and_first_party_presence` on official domain |
| Active market activity | `market_making_or_hft_activity` |
| Professional market presence | `institutional_or_professional_presence` |
| Commercial capacity | `commercial_capacity` |

| Crypto Payments | Required reviewed claim |
|---|---|
| Operational business | `operational_business` |
| Genuine payment use case | `crypto_payment_product_or_infrastructure` |
| Business / merchant focus | `business_customer_or_merchant_focus` |
| Commercial capacity | `commercial_capacity` |

Missing claims remain UNKNOWN; this adapter does not infer FAIL or fraud.
Commercial metric values and calculation methods must be supplied explicitly
in a JSON file. Every metric's source URL must already exist in the selected
pipeline's reviewed evidence records; the decision engine validates this
provenance. No score or metric is invented by this command.

Commercial metric provenance is also claim-specific. A URL that merely appears
somewhere in the evidence table is not sufficient:

| Pipeline metric | Required supporting reviewed claim |
|---|---|
| HFT liquidity / trading activity | `market_making_or_hft_activity` |
| HFT market quality need | `market_making_or_hft_activity` |
| HFT professional maturity | `institutional_or_professional_presence` |
| HFT buying signals | `buying_signals` |
| HFT ability to pay | `commercial_capacity` |
| Payments operational maturity | `operational_business` |
| Payments activity | `crypto_payment_product_or_infrastructure` |
| Payments expansion / adoption | `business_customer_or_merchant_focus` |
| Crypto-payment fit | `crypto_payment_product_or_infrastructure` |
| Payments ability to pay | `commercial_capacity` |

For example, an identity-only page cannot be cited as the basis for an
ability-to-pay score. The evidence record's source URL and mapped claim must
both match the metric's provenance. HFT buying-signal evidence is treated as a
90-day observation and can be added through the `evidence add` CLI command.

The decision engine repeats the critical checks at its own boundary, so a
caller cannot bypass them by submitting a hand-built decision payload. Every
hard check marked PASS must have a reviewed evidence item carrying the exact
mapped claim. A VERIFIED identity additionally requires a timezone-aware,
fresh identity record on the supplied `company_website` host (or a subdomain
of that host). The recorded company website is included automatically by both CLI decision
paths. The `decide` command deliberately ignores identity, hard-check, and
evidence assertions in its JSON input; it reads those only from the reviewed
database and accepts the JSON file solely for explicit commercial metrics.

The engine also independently rejects malformed/nonstandard-port HTTPS source
URLs, timezone-naive timestamps, evidence beyond the claim-specific age limit,
evidence materially dated in the future, and commercial metrics older than 90
days or materially dated in the future. The reviewed-evidence adapter remains
responsible for returning stale records as explicit gaps; the decision engine
is a second fail-closed boundary.

Example:

    python -m bd_master decide-reviewed COMPANY_ID --pipeline market_making_hft --metrics metrics.json --db bd_master.sqlite3

The resulting immutable decision is saved. Only a decision that independently
passes identity, every hard gate, evidence-confidence and commercial thresholds
appears in internal submissions. This does not send messages or contact leads.


## Evidence freshness policy

The decision bridge excludes evidence that is too old or has a timezone-naive,
invalid, or materially future-dated timestamp. Missing or stale evidence leaves
the corresponding hard check UNKNOWN; it is not treated as proof of failure or
fraud. Excluded records and reasons are returned in the command output.

Current conservative maximum ages:

| Evidence claim | Maximum age |
|---|---:|
| Official company identity | 365 days |
| HFT / market-making activity | 90 days |
| Institutional / professional presence | 180 days |
| Operational business | 180 days |
| Crypto payment product / infrastructure | 90 days |
| Business customer / merchant focus | 180 days |
| Commercial capacity | 180 days |
| Other reviewed evidence | 180 days |
| Commercial metric observations | 90 days |

These are conservative operating defaults, not universal truths. They should be
reviewed against source update frequency and the actual buying cycle before
deployment. A metric tied to stale supporting evidence is excluded as well.
The decision report lists stale evidence and metrics so operators can refresh
the underlying sources rather than silently relying on old facts.

## Stored metric observations and scheduled evaluation

Commercial metric observations can be stored explicitly after review:

    python -m bd_master metric add COMPANY_ID --pipeline market_making_hft --name liquidity_and_trading_activity --value 78 --source-url https://company.example/markets --observed-at 2026-12-23T10:00:00+00:00 --method "Reviewed 30-day liquidity rubric v1" --reviewer analyst --db data/bd_master.sqlite3
    python -m bd_master metric list COMPANY_ID --pipeline market_making_hft --db data/bd_master.sqlite3

The repository accepts only metric names defined for the selected pipeline,
valid 0–100 values, timezone-aware observations, standard-port HTTPS sources,
and a source URL that has reviewed evidence for the metric's mapped claim.
Observations are append-only and audited; the latest observation per metric
is used for evaluation. Stale observations are excluded by the decision
adapter rather than silently refreshed.

The scheduled `evaluate-ready` command evaluates companies from stored
pipeline-scoped reviewed evidence and latest reviewed metric observations:

    python -m bd_master evaluate-ready --db data/bd_master.sqlite3 --fail-on-error

The `--fail-on-error` option makes a scheduled run exit non-zero if any
company/pipeline evaluation fails, so a partial evaluation cannot be reported
as a successful run. The default remains suitable for exploratory CLI use.

It skips companies with no reviewed inputs, isolates per-company errors, and
persists immutable decision snapshots. Identical consecutive decisions are
idempotent and do not create duplicate snapshots. A latest non-eligible
decision supersedes an earlier eligible submission. Only qualified decisions
appear in the internal submission list; no outreach is sent.
